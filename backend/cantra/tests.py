from datetime import time, timedelta
from decimal import Decimal
from io import StringIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    ActividadAlimentacion,
    CambioActividad,
    Canino,
    Estancia,
    HorarioEstancia,
    HorarioPlan,
    ModeloAnomalia,
    PlanAlimentacion,
    PuntuacionAnomalia,
    RevisionAnomalia,
    SnapshotCaracteristicas,
    RestriccionCanina,
    VersionPlan,
)
from .services import (
    correct_activity,
    activate_anomaly_model,
    create_plan,
    deactivate_canine,
    deactivate_plan,
    generate_activities,
    evaluate_anomaly_model,
    feature_values,
    record_execution,
    score_snapshot,
    create_stay,
    revise_plan,
    revise_stay_schedule,
    review_anomaly,
    train_anomaly_model,
)
from .synthetic_model import FEATURE_NAMES, predict_synthetic_snapshots
from .synthetic_model import (
    FEATURE_NAMES,
    generate_synthetic_records,
    synthetic_partition_counts,
)


User = get_user_model()


class FeedingWorkflowTests(TestCase):
    def setUp(self):
        suffix = uuid4().hex
        self.user = User.objects.create_user(
            username=f'caregiver-{suffix}',
            password='safe-test-password',
        )
        self.admin = User.objects.create_user(
            username=f'admin-{suffix}',
            password='safe-test-password',
        )
        self.canine = Canino.objects.create(nombre='Luna')

    def create_activity(self, scheduled_at):
        plan, _ = PlanAlimentacion.objects.get_or_create(canino=self.canine)
        number = plan.versiones.count() + 1
        start = timezone.localdate() - timedelta(days=number)
        version = VersionPlan.objects.create(
            plan=plan,
            numero_version=number,
            tipo_alimento='Alimento balanceado',
            cantidad=Decimal('0.250'),
            unidad='kg',
            vigente_desde=start,
            vigente_hasta=start + timedelta(days=1),
            creada_por=self.admin,
            cerrada_en=timezone.now(),
            cerrada_por=self.admin,
        )
        weekday = scheduled_at.astimezone(timezone.get_current_timezone()).isoweekday()
        schedule = HorarioPlan.objects.create(
            version_plan=version,
            dia_semana_iso=weekday,
            hora_local=scheduled_at.astimezone(timezone.get_current_timezone()).time().replace(
                tzinfo=None
            ),
        )
        return ActividadAlimentacion.objects.create(
            horario_plan=schedule,
            programada_para=scheduled_at,
        )

    def generate_for_canine(self, target_date):
        return [
            activity
            for activity in generate_activities(target_date)
            if activity.canino.id == self.canine.id
        ]

    def test_activity_generation_is_idempotent_for_a_plan_schedule(self):
        target = timezone.localdate()
        create_plan(
            self.canine,
            {
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': Decimal('0.250'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': target.isoweekday(), 'hora_local': time(23, 55)}],
            self.admin,
        )

        first_run = StringIO()
        second_run = StringIO()
        call_command('generate_activities', fecha=target.isoformat(), stdout=first_run)
        call_command('generate_activities', fecha=target.isoformat(), stdout=second_run)
        self.assertRegex(first_run.getvalue(), r'Actividades nuevas generadas: [1-9]\d*')
        self.assertIn('Actividades nuevas generadas: 0', second_run.getvalue())
        self.assertEqual(
            ActividadAlimentacion.objects.filter(
                horario_plan__version_plan__plan__canino=self.canine,
            ).count(),
            1,
        )

    def test_plan_revision_preserves_already_generated_activity(self):
        target = timezone.localdate()
        plan = create_plan(
            self.canine,
            {
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': Decimal('0.250'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': target.isoweekday(), 'hora_local': time(23, 55)}],
            self.admin,
        )
        activity = self.generate_for_canine(target)[0]
        revised = revise_plan(
            plan,
            {
                'tipo_alimento': 'Alimento nuevo',
                'cantidad': Decimal('0.300'),
                'unidad': 'g',
            },
            [{'dia_semana_iso': target.isoweekday(), 'hora_local': time(23, 56)}],
            self.admin,
        )

        activity.refresh_from_db()
        first_version = revised.versiones.get(numero_version=1)
        second_version = revised.versiones.get(numero_version=2)
        self.assertEqual(activity.horario_plan.version_plan, first_version)
        self.assertEqual(first_version.vigente_hasta, target + timedelta(days=1))
        self.assertEqual(second_version.vigente_desde, target + timedelta(days=1))

    def test_deactivating_a_plan_with_a_future_version_stops_generation(self):
        target = timezone.localdate()
        plan = create_plan(
            self.canine,
            {
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': Decimal('0.250'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': target.isoweekday(), 'hora_local': time(23, 55)}],
            self.admin,
        )
        revise_plan(
            plan,
            {
                'tipo_alimento': 'Alimento nuevo',
                'cantidad': Decimal('0.300'),
                'unidad': 'g',
            },
            [{'dia_semana_iso': (target + timedelta(days=1)).isoweekday(), 'hora_local': time(8, 0)}],
            self.admin,
        )
        future_activity = self.generate_for_canine(target + timedelta(days=1))[0]

        deactivate_plan(plan, self.admin)

        plan.refresh_from_db()
        future_activity.refresh_from_db()
        self.assertFalse(plan.activo)
        self.assertEqual(future_activity.estado, ActividadAlimentacion.Estado.CANCELADA)
        self.assertEqual(future_activity.cancelada_por, self.admin)
        self.assertEqual(future_activity.cambios_auditados.count(), 1)
        self.assertEqual(self.generate_for_canine(target + timedelta(days=1)), [])

    def test_deactivating_a_canine_cancels_future_stay_activities(self):
        target = timezone.localdate() + timedelta(days=1)
        self.create_stay(target, target, general=[time(8, 0)])
        future_activity = self.generate_for_canine(target)[0]

        deactivate_canine(self.canine, self.admin)

        future_activity.refresh_from_db()
        self.canine.refresh_from_db()
        self.assertFalse(self.canine.activo)
        self.assertEqual(future_activity.estado, ActividadAlimentacion.Estado.CANCELADA)
        self.assertEqual(future_activity.cancelada_por, self.admin)
        self.assertEqual(future_activity.cambios_auditados.count(), 1)
        self.assertEqual(self.generate_for_canine(target), [])

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_activity_list_hides_existing_pending_activity_for_inactive_plan(self):
        target = timezone.localdate() + timedelta(days=1)
        self.create_stay(target, target, general=[time(8, 0)])
        future_activity = self.generate_for_canine(target)[0]
        plan = PlanAlimentacion.objects.get(canino=self.canine)
        plan.activo = False
        plan.save(update_fields=['activo'])
        staff_group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(staff_group)
        client = APIClient()
        client.force_authenticate(user=self.user)

        response = client.get(
            f'/api/actividades/?fecha={target.isoformat()}&canino={self.canine.id}'
        )
        history_response = client.get(
            f'/api/actividades/?fecha={target.isoformat()}&canino={self.canine.id}'
            '&incluir_inactivos=true'
        )

        future_activity.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])
        self.assertEqual(history_response.status_code, 200)
        self.assertEqual(len(history_response.data), 1)
        self.assertEqual(future_activity.estado, ActividadAlimentacion.Estado.PENDIENTE)

    def test_late_execution_requires_reason_and_keeps_timestamp(self):
        scheduled = timezone.now() - timedelta(minutes=5)
        activity = self.create_activity(scheduled)

        with self.assertRaises(ValidationError):
            record_execution(activity, self.user)

        result = record_execution(activity, self.user, delay_reason='Demora operativa')
        self.assertEqual(result.estado, ActividadAlimentacion.Estado.REALIZADA_CON_RETRASO)
        self.assertEqual(result.programada_para, scheduled)
        self.assertGreater(result.ejecutada_en, result.programada_para)
        self.assertEqual(result.motivo_retraso, 'Demora operativa')
        self.assertEqual(result.snapshots.count(), 1)
        snapshot = result.snapshots.get()
        self.assertEqual(snapshot.version_esquema, ModeloAnomalia.VERSION_ESQUEMA)
        self.assertGreater(snapshot.valores['temporal_offset_minutes'], 0)
        self.assertNotIn('delay_minutes', snapshot.valores)

    def test_signed_temporal_feature_distinguishes_early_on_time_and_late(self):
        scheduled = timezone.now()
        activity = self.create_activity(scheduled)
        pending_features = feature_values(activity)
        self.assertEqual(pending_features['is_executed'], 0.0)
        self.assertEqual(pending_features['temporal_offset_minutes'], 0.0)
        self.assertEqual(pending_features['absolute_temporal_offset_minutes'], 0.0)

        for offset, expected in (
            (timedelta(minutes=-25), -25.0),
            (timedelta(0), 0.0),
            (timedelta(minutes=18), 18.0),
        ):
            activity.ejecutada_en = scheduled + offset
            features = feature_values(activity)
            self.assertEqual(features['temporal_offset_minutes'], expected)
            self.assertEqual(features['absolute_temporal_offset_minutes'], abs(expected))
            self.assertNotIn('delay_minutes', features)

    def test_recording_early_execution_saves_negative_offset(self):
        scheduled = timezone.now() + timedelta(minutes=45)
        activity = self.create_activity(scheduled)

        result = record_execution(activity, self.user)

        self.assertEqual(result.estado, ActividadAlimentacion.Estado.REALIZADA)
        snapshot = result.snapshots.get()
        self.assertLess(snapshot.valores['temporal_offset_minutes'], -44)

    def test_active_legacy_model_does_not_score_new_feature_schema(self):
        legacy_model = ModeloAnomalia.objects.create(
            version='legacy-schema-active',
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA_LEGACY,
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['delay_minutes']},
            umbral=0.0,
            metodo_calibracion='legacy',
            entrenado_en=timezone.now(),
            artefacto_uri='models/legacy.pkl',
            artefacto_sha256='a' * 64,
            conjunto_entrenamiento_uri='snapshot_ids:legacy',
            conjunto_entrenamiento_sha256='b' * 64,
            cantidad_entrenamiento=100,
            cantidad_actividades_entrenamiento=100,
            cantidad_patrones_entrenamiento_distintos=10,
            conjunto_calibracion_uri='snapshot_ids:legacy-calibration',
            cantidad_calibracion=30,
            conjunto_prueba_uri='snapshot_ids:legacy-test',
            cantidad_prueba=30,
            estado_ciclo=ModeloAnomalia.Estado.ACTIVO,
            activo=True,
        )
        activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        snapshot = SnapshotCaracteristicas.objects.create(
            actividad=activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'temporal_offset_minutes': 2.0},
        )

        self.assertIsNone(score_snapshot(snapshot))
        self.assertFalse(PuntuacionAnomalia.objects.filter(
            snapshot=snapshot,
            modelo=legacy_model,
        ).exists())

    def test_active_signed_offset_v2_model_does_not_score_v4_snapshot(self):
        previous_model = ModeloAnomalia.objects.create(
            version='signed-offset-v2-active',
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA_SIGNED_OFFSET,
            entrenado_en=timezone.now(),
            artefacto_uri='models/signed-offset-v2.pkl',
            artefacto_sha256='d' * 64,
            estado_ciclo=ModeloAnomalia.Estado.ACTIVO,
            activo=True,
        )
        activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        snapshot = SnapshotCaracteristicas.objects.create(
            actividad=activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'temporal_offset_minutes': 2.0},
        )

        self.assertIsNone(score_snapshot(snapshot))
        self.assertFalse(PuntuacionAnomalia.objects.filter(
            snapshot=snapshot,
            modelo=previous_model,
        ).exists())

    def test_synthetic_data_covers_signed_timing_scenarios_with_v3_features(self):
        records = generate_synthetic_records()
        self.assertEqual(len(records), 360)
        self.assertTrue(all(set(record['features']) == set(FEATURE_NAMES) for record in records))
        self.assertEqual(
            synthetic_partition_counts(len(records)),
            {'training': 240, 'calibration': 60, 'test': 60},
        )
        self.assertEqual(len({record['synthetic_activity_id'] for record in records}), 360)
        self.assertEqual(len({record['synthetic_profile_id'] for record in records}), 10)
        self.assertTrue(all(record['label'] == 0 for record in records[:300]))
        self.assertEqual(sum(record['label'] for record in records[300:]), 8)

        scenario_counts = {}
        for record in records:
            scenario_counts[record['scenario']] = scenario_counts.get(record['scenario'], 0) + 1
            features = record['features']
            offset = features['temporal_offset_minutes']
            self.assertEqual(features['absolute_temporal_offset_minutes'], abs(offset))
            self.assertGreaterEqual(features['scheduled_hour'], 7)
            self.assertLessEqual(features['scheduled_hour'], 20)
            self.assertGreaterEqual(features['planned_quantity'], 0.14)
            self.assertLessEqual(features['planned_quantity'], 0.55)

        self.assertEqual(scenario_counts['excessive_early'], 4)
        self.assertEqual(scenario_counts['excessive_delay'], 4)
        for record in records[300:]:
            if record['scenario'] == 'excessive_early':
                self.assertLessEqual(record['signed_deviation_minutes'], -90)
            elif record['scenario'] == 'excessive_delay':
                self.assertGreaterEqual(record['signed_deviation_minutes'], 90)
            else:
                self.assertLessEqual(abs(record['signed_deviation_minutes']), 45)

    def test_dashboard_categories_are_mutually_exclusive(self):
        pending = self.create_activity(timezone.now() + timedelta(hours=1))
        overdue = self.create_activity(timezone.now() - timedelta(hours=1))
        done = self.create_activity(timezone.now() - timedelta(hours=2))
        done.estado = ActividadAlimentacion.Estado.REALIZADA
        done.ejecutada_en = done.programada_para
        done.responsable = self.user
        done.save()

        categories = [item.categoria_panel for item in (pending, overdue, done)]
        self.assertEqual(categories, ['pendiente', 'retrasada', 'realizada'])
        self.assertEqual(len(set(categories)), 3)

    def test_correction_adds_immutable_audit_values(self):
        activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        record_execution(activity, self.user, delay_reason='Demora')
        corrected = correct_activity(activity, {'observaciones': 'Registro revisado'}, self.admin)

        audit = CambioActividad.objects.get(actividad=activity)
        self.assertEqual(corrected.observaciones, 'Registro revisado')
        self.assertEqual(audit.valores_anteriores['observaciones'], None)
        self.assertEqual(audit.valores_nuevos['observaciones'], 'Registro revisado')
        self.assertEqual(set(audit.valores_anteriores), {
            'programada_para', 'estado', 'ejecutada_en', 'responsable_id',
            'observaciones', 'motivo_retraso', 'horario_plan_id', 'estancia_id',
            'version_horario_id', 'version_plan_snapshot_id', 'cancelada_en',
            'cancelada_por_id',
        })
        self.assertEqual(audit.administrador, self.admin)

    def test_model_evaluation_rejects_snapshots_used_for_training(self):
        activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        snapshot = SnapshotCaracteristicas.objects.create(
            actividad=activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'feature': 1.0},
        )
        model = ModeloAnomalia.objects.create(
            version='test-1',
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['feature']},
            entrenado_en=timezone.now(),
            artefacto_uri='models/test.pkl',
            artefacto_sha256='a' * 64,
            conjunto_entrenamiento_uri=f'snapshot_ids:{snapshot.id}',
            conjunto_entrenamiento_sha256='b' * 64,
            cantidad_entrenamiento=1,
            conjunto_prueba_uri=f'snapshot_ids:{snapshot.id}',
        )

        with self.assertRaisesMessage(ValidationError, 'no puede incluir snapshots'):
            evaluate_anomaly_model(model, [snapshot])

    def test_model_evaluation_requires_a_reserved_test_set(self):
        training_activity = self.create_activity(timezone.now() - timedelta(minutes=4))
        test_activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        training_snapshot = SnapshotCaracteristicas.objects.create(
            actividad=training_activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'feature': 1.0},
        )
        test_snapshot = SnapshotCaracteristicas.objects.create(
            actividad=test_activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'feature': 2.0},
        )
        model = ModeloAnomalia.objects.create(
            version='test-without-reserved-set',
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['feature']},
            entrenado_en=timezone.now(),
            artefacto_uri='models/test.pkl',
            artefacto_sha256='e' * 64,
            conjunto_entrenamiento_uri=f'snapshot_ids:{training_snapshot.id}',
            conjunto_entrenamiento_sha256='f' * 64,
            cantidad_entrenamiento=1,
        )

        with self.assertRaisesMessage(ValidationError, 'conjunto de prueba reservado'):
            evaluate_anomaly_model(model, [test_snapshot])

    def test_model_evaluation_reports_metrics_with_one_class_label(self):
        training_activity = self.create_activity(timezone.now() - timedelta(minutes=4))
        test_activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        training_snapshot = SnapshotCaracteristicas.objects.create(
            actividad=training_activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'feature': 1.0},
        )
        test_snapshot = SnapshotCaracteristicas.objects.create(
            actividad=test_activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'feature': 2.0},
        )
        model = ModeloAnomalia.objects.create(
            version='test-2',
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['feature']},
            entrenado_en=timezone.now(),
            artefacto_uri='models/test.pkl',
            artefacto_sha256='c' * 64,
            conjunto_entrenamiento_uri=f'snapshot_ids:{training_snapshot.id}',
            conjunto_entrenamiento_sha256='d' * 64,
            cantidad_entrenamiento=1,
            conjunto_prueba_uri=f'snapshot_ids:{test_snapshot.id}',
        )
        score = PuntuacionAnomalia.objects.create(
            snapshot=test_snapshot,
            modelo=model,
            puntuacion=-0.1,
        )
        RevisionAnomalia.objects.create(
            puntuacion=score,
            decision=RevisionAnomalia.Decision.CONFIRMADA,
            comentario='Revisada para evaluación.',
            revisada_por=self.admin,
        )

        class Estimator:
            def decision_function(self, values):
                return [-0.1] * len(values)

        with patch('cantra.services._load_estimator', return_value=Estimator()):
            evaluation = evaluate_anomaly_model(model, [test_snapshot])

        self.assertEqual(evaluation.cantidad_registros, 1)
        self.assertEqual(evaluation.cantidad_etiquetados, 1)
        self.assertEqual(evaluation.precision_score, Decimal('1.00000'))
        self.assertEqual(evaluation.recall, Decimal('1.00000'))
        self.assertEqual(evaluation.f1_score, Decimal('1.00000'))

    def test_training_records_exact_snapshot_ids_used(self):
        snapshots = []
        for offset in range(2):
            activity = self.create_activity(
                timezone.now() - timedelta(minutes=5 - offset)
            )
            snapshots.append(SnapshotCaracteristicas.objects.create(
                actividad=activity,
                numero_snapshot=1,
                version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                valores={'feature': float(offset + 1)},
            ))

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                model = train_anomaly_model('test-training', experimental=True)

        self.assertEqual(model.cantidad_entrenamiento, 2)
        self.assertEqual(
            set(model.conjunto_entrenamiento_uri.removeprefix('snapshot_ids:').split(',')),
            {str(snapshot.id) for snapshot in snapshots},
        )
        self.assertEqual(len(model.conjunto_entrenamiento_sha256), 64)
        self.assertEqual(model.estado_operativo, 'insuficiente')
        self.assertFalse(model.activo)
        self.assertIsNone(model.umbral)
        with self.assertRaisesMessage(ValidationError, 'Solo puede activarse'):
            activate_anomaly_model(model, self.admin)

    def create_ml_cohort(self):
        snapshots = []
        for offset in range(6):
            activity = self.create_activity(
                timezone.now() - timedelta(minutes=10 - offset)
            )
            snapshots.append(SnapshotCaracteristicas.objects.create(
                actividad=activity,
                numero_snapshot=1,
                version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                valores={'feature': float(offset)},
            ))
            if offset == 0:
                snapshots.append(SnapshotCaracteristicas.objects.create(
                    actividad=activity,
                    numero_snapshot=2,
                    version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                    valores={'feature': 0.5},
                ))
        return snapshots

    @override_settings(
        CANTRA_ML_MIN_TRAINING_ACTIVITIES=2,
        CANTRA_ML_MIN_DISTINCT_TRAINING_PATTERNS=2,
        CANTRA_ML_MIN_CALIBRATION_ACTIVITIES=2,
        CANTRA_ML_MIN_TEST_ACTIVITIES=2,
        CANTRA_ML_TARGET_FALSE_ALERT_RATE=0.25,
    )
    def test_candidate_splits_latest_snapshot_per_activity_into_disjoint_sets(self):
        snapshots = self.create_ml_cohort()

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                model = train_anomaly_model('test-partitions')

        training_ids = set(
            model.conjunto_entrenamiento_uri.removeprefix('snapshot_ids:').split(',')
        )
        calibration_ids = set(
            model.conjunto_calibracion_uri.removeprefix('snapshot_ids:').split(',')
        )
        test_ids = set(model.conjunto_prueba_uri.removeprefix('snapshot_ids:').split(','))
        self.assertEqual(model.cantidad_entrenamiento, 2)
        self.assertEqual(model.cantidad_calibracion, 2)
        self.assertEqual(model.cantidad_prueba, 2)
        self.assertEqual(len(training_ids), 2)
        self.assertEqual(len(calibration_ids), 2)
        self.assertEqual(len(test_ids), 2)
        self.assertFalse(training_ids & calibration_ids)
        self.assertFalse(training_ids & test_ids)
        self.assertFalse(calibration_ids & test_ids)
        training_activities = set(
            SnapshotCaracteristicas.objects.filter(pk__in=training_ids)
            .values_list('actividad_id', flat=True)
        )
        calibration_activities = set(
            SnapshotCaracteristicas.objects.filter(pk__in=calibration_ids)
            .values_list('actividad_id', flat=True)
        )
        test_activities = set(
            SnapshotCaracteristicas.objects.filter(pk__in=test_ids)
            .values_list('actividad_id', flat=True)
        )
        self.assertFalse(training_activities & calibration_activities)
        self.assertFalse(training_activities & test_activities)
        self.assertFalse(calibration_activities & test_activities)
        self.assertIn(str(snapshots[1].id), training_ids)
        self.assertNotIn(str(snapshots[0].id), training_ids)
        self.assertEqual(model.metodo_calibracion, 'calibration_lower_tail_quantile')
        self.assertIsNotNone(model.umbral)
        self.assertEqual(model.estado_operativo, ModeloAnomalia.Estado.CANDIDATO)
        self.assertFalse(model.activo)

    @override_settings(
        CANTRA_ML_MIN_TRAINING_ACTIVITIES=2,
        CANTRA_ML_MIN_DISTINCT_TRAINING_PATTERNS=2,
        CANTRA_ML_MIN_CALIBRATION_ACTIVITIES=2,
        CANTRA_ML_MIN_TEST_ACTIVITIES=2,
        CANTRA_ML_MIN_EVALUATION_LABELS=2,
        CANTRA_ML_TARGET_FALSE_ALERT_RATE=0.25,
        ALLOWED_HOSTS=['testserver'],
    )
    def test_reviewed_candidate_can_be_evaluated_and_activated_without_rewriting_history(self):
        legacy_model = ModeloAnomalia.objects.create(
            version='1.0.0',
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['feature']},
            entrenado_en=timezone.now(),
            artefacto_uri='models/legacy.pkl',
            artefacto_sha256='a' * 64,
            conjunto_entrenamiento_uri='snapshot_ids:legacy',
            conjunto_entrenamiento_sha256='b' * 64,
            cantidad_entrenamiento=2,
            activo=True,
        )
        snapshots = self.create_ml_cohort()
        historical_score = PuntuacionAnomalia.objects.create(
            snapshot=snapshots[0],
            modelo=legacy_model,
            puntuacion=0.125,
        )
        legacy_threshold = legacy_model.umbral
        legacy_digest = legacy_model.artefacto_sha256

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                candidate = train_anomaly_model('test-2.0.0')
                test_ids = candidate.conjunto_prueba_uri.removeprefix('snapshot_ids:').split(',')
                test_snapshots = list(SnapshotCaracteristicas.objects.filter(pk__in=test_ids))
                test_scores = [
                    PuntuacionAnomalia.objects.get(modelo=candidate, snapshot=snapshot)
                    for snapshot in test_snapshots
                ]
                client = APIClient()
                staff_group, _ = Group.objects.get_or_create(name='Personal')
                self.user.groups.add(staff_group)
                client.force_authenticate(user=self.user)
                review_response = client.post(
                    f'/api/anomalias/{test_scores[0].id}/revision/',
                    {
                        'decision': RevisionAnomalia.Decision.CONFIRMADA,
                        'comentario': 'No autorizado.',
                    },
                    format='json',
                )
                self.assertEqual(review_response.status_code, 403)
                review_anomaly(
                    test_scores[0],
                    RevisionAnomalia.Decision.CONFIRMADA,
                    'Señal revisada por administración.',
                    self.admin,
                )
                review_anomaly(
                    test_scores[1],
                    RevisionAnomalia.Decision.DESCARTADA,
                    'Comportamiento esperado.',
                    self.admin,
                )
                evaluation = evaluate_anomaly_model(candidate, test_snapshots)
                self.assertTrue(evaluation.metricas_confiables)

                client.force_authenticate(user=self.user)
                self.assertEqual(
                    client.post(f'/api/modelos/{candidate.id}/activar/').status_code,
                    403,
                )

                admin_group, _ = Group.objects.get_or_create(name='Administrador')
                self.admin.groups.add(admin_group)
                client.force_authenticate(user=self.admin)
                response = client.post(f'/api/modelos/{candidate.id}/activar/')

        self.assertEqual(response.status_code, 200)
        candidate.refresh_from_db()
        legacy_model.refresh_from_db()
        historical_score.refresh_from_db()
        self.assertEqual(candidate.estado_operativo, ModeloAnomalia.Estado.ACTIVO)
        self.assertEqual(candidate.activado_por, self.admin)
        self.assertEqual(legacy_model.estado_ciclo, ModeloAnomalia.Estado.INACTIVO)
        self.assertEqual(legacy_model.umbral, legacy_threshold)
        self.assertEqual(legacy_model.artefacto_sha256, legacy_digest)
        self.assertEqual(historical_score.puntuacion, 0.125)
        self.assertEqual(historical_score.modelo, legacy_model)
        self.assertEqual(RevisionAnomalia.objects.filter(
            puntuacion__modelo=candidate,
            revisada_por=self.admin,
        ).count(), 2)

    @override_settings(
        CANTRA_ML_MIN_TRAINING_ACTIVITIES=2,
        CANTRA_ML_MIN_DISTINCT_TRAINING_PATTERNS=2,
        CANTRA_ML_MIN_CALIBRATION_ACTIVITIES=2,
        CANTRA_ML_MIN_TEST_ACTIVITIES=2,
        CANTRA_ML_TARGET_FALSE_ALERT_RATE=0.25,
    )
    def test_repeated_training_patterns_are_not_sufficient_even_across_activities(self):
        for offset, value in enumerate([1.0, 1.0, 2.0, 3.0, 4.0, 5.0]):
            activity = self.create_activity(
                timezone.now() - timedelta(minutes=10 - offset)
            )
            SnapshotCaracteristicas.objects.create(
                actividad=activity,
                numero_snapshot=1,
                version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                valores={'feature': value},
            )

        with self.assertRaisesMessage(ValidationError, 'Diversidad insuficiente'):
            train_anomaly_model('duplicate-patterns')

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                experimental = train_anomaly_model(
                    'experimental-duplicate-patterns',
                    experimental=True,
                )
        self.assertEqual(experimental.cantidad_actividades_entrenamiento, 2)
        self.assertEqual(experimental.cantidad_patrones_entrenamiento_distintos, 1)
        self.assertEqual(experimental.estado_operativo, 'insuficiente')
        self.assertIsNotNone(experimental.umbral)
        with self.assertRaisesMessage(ValidationError, 'Solo puede activarse'):
            activate_anomaly_model(experimental, self.admin)

    def test_threshold_comparison_is_strict_and_operational_delay_is_independent(self):
        model = ModeloAnomalia.objects.create(
            version='threshold-equality',
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['feature']},
            entrenado_en=timezone.now(),
            artefacto_uri='models/threshold.pkl',
            artefacto_sha256='c' * 64,
            umbral=0.0,
        )
        activity = self.create_activity(timezone.now() - timedelta(minutes=2))
        snapshot = SnapshotCaracteristicas.objects.create(
            actividad=activity,
            numero_snapshot=1,
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores={'feature': 0.0},
        )
        score = PuntuacionAnomalia.objects.create(
            snapshot=snapshot,
            modelo=model,
            puntuacion=0.0,
        )
        self.assertEqual(score.clasificacion, 'habitual')

        with override_settings(CANTRA_OPERATIONAL_DELAY_MINUTES=60):
            light_delay = self.create_activity(timezone.now() - timedelta(minutes=20))
            light_delay.estado = ActividadAlimentacion.Estado.REALIZADA_CON_RETRASO
            light_delay.ejecutada_en = light_delay.programada_para + timedelta(minutes=20)
            light_delay.responsable = self.user
            light_delay.motivo_retraso = 'Demora menor'
            light_delay.save()

            threshold_delay = self.create_activity(timezone.now() - timedelta(minutes=120))
            threshold_delay.estado = ActividadAlimentacion.Estado.REALIZADA_CON_RETRASO
            threshold_delay.ejecutada_en = threshold_delay.programada_para + timedelta(minutes=60)
            threshold_delay.responsable = self.user
            threshold_delay.motivo_retraso = 'Demora en el umbral operativo'
            threshold_delay.save()

            severe_pending = self.create_activity(timezone.now() - timedelta(minutes=61))

            self.assertFalse(light_delay.alerta_operativa_retraso)
            self.assertTrue(threshold_delay.alerta_operativa_retraso)
            self.assertTrue(severe_pending.alerta_operativa_retraso)

    @override_settings(CANTRA_ML_MIN_TRAINING_ACTIVITIES=100)
    def test_insufficient_training_requires_explicit_experimental_flag(self):
        for offset in range(2):
            activity = self.create_activity(timezone.now() - timedelta(minutes=5 - offset))
            SnapshotCaracteristicas.objects.create(
                actividad=activity,
                numero_snapshot=1,
                version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                valores={'feature': float(offset)},
            )

        with self.assertRaisesMessage(ValidationError, 'Entrenamiento insuficiente'):
            train_anomaly_model('insufficient-without-experimental')
        self.assertFalse(ModeloAnomalia.objects.filter(
            version='insufficient-without-experimental',
        ).exists())

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_excel_report_is_restricted_to_administrators(self):
        client = APIClient()
        staff_group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(staff_group)
        client.force_authenticate(user=self.user)
        url = f'/api/reportes/alimentacion.xlsx?desde={timezone.localdate()}&hasta={timezone.localdate()}'
        self.assertEqual(client.get(url).status_code, 403)

        group, _ = Group.objects.get_or_create(name='Administrador')
        self.admin.groups.add(group)
        client.force_authenticate(user=self.admin)
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_staff_login_uses_csrf_and_cannot_manage_users(self):
        group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(group)
        client = APIClient(enforce_csrf_checks=True)
        client.get('/api/csrf/')
        csrf_token = client.cookies['csrftoken'].value

        response = client.post(
            '/api/auth/login/',
            {'username': self.user.username, 'password': 'safe-test-password'},
            format='json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['user']['role'], 'Personal')
        self.assertEqual(client.get('/api/auth/me/').data['user']['role'], 'Personal')
        self.assertEqual(client.get('/api/usuarios/').status_code, 403)

    def test_inactive_account_message_requires_the_correct_password(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        client = APIClient()

        inactive_response = client.post(
            '/api/auth/login/',
            {'username': self.user.username, 'password': 'safe-test-password'},
            format='json',
        )
        self.assertEqual(inactive_response.status_code, 403)
        self.assertEqual(
            inactive_response.data['detail'],
            'La cuenta está desactivada. Contacta al administrador.',
        )

        invalid_response = client.post(
            '/api/auth/login/',
            {'username': self.user.username, 'password': 'wrong-password'},
            format='json',
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertEqual(
            invalid_response.data['detail'],
            'Usuario o contraseña incorrectos.',
        )

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_canine_creation_saves_restrictions_with_the_profile(self):
        admin_group, _ = Group.objects.get_or_create(name='Administrador')
        self.admin.groups.add(admin_group)
        client = APIClient()
        client.force_authenticate(user=self.admin)

        response = client.post(
            '/api/caninos/',
            {
                'nombre': f'Nube-{uuid4().hex[:8]}',
                'restricciones_nuevas': [
                    {'tipo': RestriccionCanina.Tipo.ALERGIA, 'descripcion': '  Pollo  '},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['restricciones'][0]['descripcion'], 'Pollo')

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_dashboard_returns_operational_metrics_without_overlapping_categories(self):
        staff_group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(staff_group)
        today = timezone.localdate()
        self.create_stay(today, today)
        client = APIClient()
        client.force_authenticate(user=self.user)

        response = client.get('/api/actividades/hoy/')

        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.data['caninos_total'], 1)
        self.assertEqual(response.data['conteos']['programadas'], 2)
        self.assertEqual(
            response.data['conteos']['programadas'],
            response.data['conteos']['pendiente']
            + response.data['conteos']['realizada']
            + response.data['conteos']['retrasada'],
        )
        self.assertIsNone(response.data['anomalias_pendientes'])

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_weekly_activity_query_returns_stay_events_and_rejects_long_ranges(self):
        staff_group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(staff_group)
        target = timezone.localdate() + timedelta(days=1)
        self.create_stay(target, target)
        client = APIClient()
        client.force_authenticate(user=self.user)

        response = client.get(
            f'/api/actividades/?desde={target.isoformat()}&hasta={target.isoformat()}&canino={self.canine.id}'
        )
        too_long = client.get(
            f'/api/actividades/?desde={target.isoformat()}&hasta={(target + timedelta(days=7)).isoformat()}'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)
        self.assertEqual(too_long.status_code, 400)

    def create_stay(self, start_date, end_date, general=None, exceptions=None):
        create_plan(
            self.canine,
            {
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': Decimal('0.250'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': start_date.isoweekday(), 'hora_local': time(8, 0)}],
            self.admin,
        )
        return create_stay(
            self.canine,
            start_date,
            end_date,
            general or [time(8, 0), time(14, 0)],
            exceptions or [],
            self.admin,
        )

    def test_stay_generation_is_limited_to_inclusive_dates_and_idempotent(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        end = today + timedelta(days=3)
        self.create_stay(start, end)

        self.assertEqual(self.generate_for_canine(today), [])
        self.assertEqual(len(self.generate_for_canine(start)), 2)
        self.assertEqual(self.generate_for_canine(start), [])
        self.assertEqual(len(self.generate_for_canine(end)), 2)
        self.assertEqual(self.generate_for_canine(end + timedelta(days=1)), [])
        self.assertEqual(ActividadAlimentacion.objects.filter(estancia__isnull=False).count(), 4)

    def test_stay_daily_exceptions_override_general_and_support_no_meals(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        end = today + timedelta(days=3)
        self.create_stay(
            start,
            end,
            exceptions=[
                {'fecha': start + timedelta(days=1), 'horarios': [time(9, 0), time(20, 0)]},
                {'fecha': start + timedelta(days=2), 'horarios': []},
            ],
        )

        counts = [
            len(self.generate_for_canine(start + timedelta(days=offset)))
            for offset in range(3)
        ]

        self.assertEqual(counts, [2, 2, 0])
        empty_day_rows = HorarioEstancia.objects.filter(
            version_horario__estancia__canino=self.canine,
            fecha=start + timedelta(days=2),
            hora_local__isnull=True,
        )
        self.assertEqual(empty_day_rows.count(), 1)

    def test_a_canine_can_have_separate_stays_but_not_overlapping_dates(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        first = self.create_stay(start, start + timedelta(days=1))
        with self.assertRaises(ValidationError):
            create_stay(
                self.canine,
                start + timedelta(days=1),
                start + timedelta(days=2),
                [time(8, 0)],
                [],
                self.admin,
            )

        second = create_stay(
            self.canine,
            start + timedelta(days=2),
            start + timedelta(days=3),
            [time(8, 0)],
            [],
            self.admin,
        )
        self.assertEqual(Estancia.objects.filter(canino=self.canine).count(), 2)
        self.assertNotEqual(first.pk, second.pk)

    def test_stay_rejects_invalid_date_range_and_out_of_range_exception(self):
        today = timezone.localdate()
        with self.assertRaisesMessage(ValidationError, 'salida'):
            create_stay(
                self.canine,
                today + timedelta(days=2),
                today + timedelta(days=1),
                [time(8, 0)],
                [],
                self.admin,
            )

        with self.assertRaises(ValidationError):
            self.create_stay(
                today + timedelta(days=1),
                today + timedelta(days=2),
                exceptions=[{
                    'fecha': today,
                    'horarios': [time(9, 0)],
                }],
            )

    def test_schedule_revision_cancels_only_future_pending_activities(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        stay = self.create_stay(start, start + timedelta(days=2), general=[time(8, 0)])
        completed = self.generate_for_canine(start)[0]
        pending = self.generate_for_canine(start + timedelta(days=1))[0]
        record_execution(completed, self.user)

        new_version = revise_stay_schedule(
            stay,
            [time(9, 0)],
            [],
            self.admin,
        )

        completed.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(completed.estado, ActividadAlimentacion.Estado.REALIZADA)
        self.assertEqual(pending.estado, ActividadAlimentacion.Estado.CANCELADA)
        self.assertEqual(pending.cambios_auditados.count(), 1)
        self.assertEqual(new_version.vigente_desde, start)
        self.assertEqual(len(self.generate_for_canine(start + timedelta(days=1))), 1)
        self.assertEqual(
            ActividadAlimentacion.objects.filter(
                estancia=stay,
                programada_para__date=start + timedelta(days=1),
                estado=ActividadAlimentacion.Estado.PENDIENTE,
            ).count(),
            1,
        )

    def test_stay_activities_keep_the_plan_version_used_at_generation(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        plan = create_plan(
            self.canine,
            {
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': Decimal('0.250'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': start.isoweekday(), 'hora_local': time(8, 0)}],
            self.admin,
        )
        stay = create_stay(
            self.canine,
            start,
            start + timedelta(days=1),
            [time(8, 0)],
            [],
            self.admin,
        )
        first_activity = self.generate_for_canine(start)[0]
        revise_plan(
            plan,
            {
                'tipo_alimento': 'Alimento nuevo',
                'cantidad': Decimal('0.300'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': (start + timedelta(days=1)).isoweekday(), 'hora_local': time(8, 0)}],
            self.admin,
        )
        second_activity = self.generate_for_canine(start + timedelta(days=1))[0]

        self.assertEqual(first_activity.version_plan_snapshot.numero_version, 1)
        self.assertEqual(second_activity.version_plan_snapshot.numero_version, 2)
        self.assertEqual(stay.actividades.count(), 2)

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_staff_can_create_stays_but_admin_only_can_revise_schedule(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        self.create_stay(start, start + timedelta(days=2))
        existing_stay = Estancia.objects.get(canino=self.canine)

        client = APIClient()
        staff_group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(staff_group)
        client.force_authenticate(user=self.user)
        payload = {
            'canino': self.canine.id,
            'fecha_ingreso': (today + timedelta(days=5)).isoformat(),
            'fecha_salida': (today + timedelta(days=6)).isoformat(),
            'horario_general': ['08:00:00'],
            'excepciones': [],
        }
        create_response = client.post('/api/estancias/', payload, format='json')
        self.assertEqual(create_response.status_code, 201)
        self.assertEqual(create_response.data['creada_por'], self.user.pk)
        self.assertEqual(client.get('/api/estancias/').status_code, 200)
        self.assertEqual(
            client.put(
                f'/api/estancias/{existing_stay.id}/',
                {
                    'fecha_ingreso': start.isoformat(),
                    'fecha_salida': (start + timedelta(days=2)).isoformat(),
                    'horario_general': ['09:00:00'],
                    'excepciones': [],
                },
                format='json',
            ).status_code,
            403,
        )

        admin_group, _ = Group.objects.get_or_create(name='Administrador')
        self.admin.groups.add(admin_group)
        client.force_authenticate(user=self.admin)
        response = client.put(
            f'/api/estancias/{existing_stay.id}/',
            {
                'fecha_ingreso': start.isoformat(),
                'fecha_salida': (start + timedelta(days=2)).isoformat(),
                'horario_general': ['09:00:00'],
                'excepciones': [
                    {'fecha': (start + timedelta(days=1)).isoformat(), 'horarios': []},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['versiones_horario']), 2)
        self.assertEqual(
            response.data['versiones_horario'][-1]['excepciones'][0]['horarios'],
            [],
        )

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_admin_can_create_a_stay_through_the_api(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        self.create_stay(start, start + timedelta(days=1))
        second_canine = Canino.objects.create(nombre=f'Rocco-{uuid4().hex[:8]}')
        create_plan(
            second_canine,
            {
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': Decimal('0.200'),
                'unidad': 'kg',
            },
            [{'dia_semana_iso': start.isoweekday(), 'hora_local': time(8, 0)}],
            self.admin,
        )
        admin_group, _ = Group.objects.get_or_create(name='Administrador')
        self.admin.groups.add(admin_group)
        client = APIClient()
        client.force_authenticate(user=self.admin)

        response = client.post(
            '/api/estancias/',
            {
                'canino': second_canine.id,
                'fecha_ingreso': start.isoformat(),
                'fecha_salida': (start + timedelta(days=1)).isoformat(),
                'horario_general': ['08:00:00', '14:00:00', '20:00:00'],
                'excepciones': [
                    {'fecha': (start + timedelta(days=1)).isoformat(), 'horarios': []},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['canino'], second_canine.id)
        self.assertEqual(
            response.data['versiones_horario'][0]['horario_general'],
            [time(8, 0), time(14, 0), time(20, 0)],
        )
        self.assertEqual(response.data['versiones_horario'][0]['excepciones'][0]['horarios'], [])

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_staff_can_create_plan_and_initial_stay_atomically_through_the_api(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        canine = Canino.objects.create(nombre=f'Kira-{uuid4().hex[:8]}')
        staff_group, _ = Group.objects.get_or_create(name='Personal')
        self.user.groups.add(staff_group)
        client = APIClient()
        client.force_authenticate(user=self.user)
        weekly_hours = [
            {'dia_semana_iso': weekday, 'hora_local': hour}
            for weekday in range(1, 8)
            for hour in ('08:00:00', '14:00:00')
        ]

        response = client.post(
            '/api/planes/con-estancia/',
            {
                'canino': canine.id,
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': '0.250',
                'unidad': 'kg',
                'horarios': weekly_hours,
                'estancia': {
                    'fecha_ingreso': start.isoformat(),
                    'fecha_salida': (start + timedelta(days=2)).isoformat(),
                    'horario_general': ['08:00:00', '14:00:00'],
                    'excepciones': [
                        {'fecha': (start + timedelta(days=1)).isoformat(), 'horarios': []},
                    ],
                },
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(PlanAlimentacion.objects.filter(canino=canine).exists())
        self.assertEqual(response.data['plan']['versiones'][0]['creada_por'], self.user.pk)
        self.assertEqual(response.data['estancia']['canino'], canine.id)
        self.assertEqual(response.data['estancia']['creada_por'], self.user.pk)
        self.assertEqual(
            response.data['estancia']['versiones_horario'][0]['excepciones'][0]['horarios'],
            [],
        )

        second_canine = Canino.objects.create(nombre=f'Milo-{uuid4().hex[:8]}')
        response = client.post(
            '/api/planes/',
            {
                'canino': second_canine.id,
                'tipo_alimento': 'Alimento balanceado',
                'cantidad': '0.200',
                'unidad': 'kg',
                'horarios': [
                    {'dia_semana_iso': start.isoweekday(), 'hora_local': '08:00:00'},
                ],
            },
            format='json',
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['versiones'][0]['creada_por'], self.user.pk)


class ScoringFailureIsolationTests(TransactionTestCase):
    def test_scoring_failure_does_not_prevent_feeding_registration(self):
        workflow = FeedingWorkflowTests('test_late_execution_requires_reason_and_keeps_timestamp')
        workflow.setUp()
        activity = workflow.create_activity(timezone.now() - timedelta(minutes=5))

        with self.assertLogs('django.db.backends.base', level='ERROR'):
            with patch(
                'cantra.services.score_snapshot',
                side_effect=ValidationError('Model unavailable'),
            ):
                result = record_execution(
                    activity,
                    workflow.user,
                    delay_reason='Demora operativa',
                )

        result.refresh_from_db()
        self.assertEqual(result.estado, ActividadAlimentacion.Estado.REALIZADA_CON_RETRASO)
        self.assertEqual(result.snapshots.count(), 1)


@override_settings(ALLOWED_HOSTS=['testserver'])
class SyntheticAnomalyDemoTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username=f'demo-admin-{uuid4().hex}',
            email='demo-admin@example.test',
            password='safe-test-password',
        )
        self.staff = User.objects.create_user(
            username=f'demo-staff-{uuid4().hex}',
            password='safe-test-password',
        )

    @override_settings(CANTRA_SYNTHETIC_DEMO_MODE=False)
    def test_demo_endpoint_returns_test_predictions_without_changing_operational_records(self):
        client = APIClient()
        client.force_authenticate(user=self.admin)
        before_counts = (
            ModeloAnomalia.objects.count(),
            SnapshotCaracteristicas.objects.count(),
            PuntuacionAnomalia.objects.count(),
            ActividadAlimentacion.objects.count(),
        )

        response = client.get('/api/anomalias/demo/')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['demo_only'])
        self.assertFalse(response.data['demo_mode'])
        self.assertEqual(response.data['test_records'], 60)
        self.assertEqual(response.data['predicted_anomalies'], 9)
        self.assertEqual(response.data['entered_activities_analyzed'], 0)
        self.assertEqual(response.data['entered_activities'], [])
        self.assertFalse(response.data['metrics']['real_world_reliable'])
        self.assertEqual(len(response.data['activities']), 60)
        self.assertEqual(before_counts, (
            ModeloAnomalia.objects.count(),
            SnapshotCaracteristicas.objects.count(),
            PuntuacionAnomalia.objects.count(),
            ActividadAlimentacion.objects.count(),
        ))

    @override_settings(CANTRA_SYNTHETIC_DEMO_MODE=True)
    def test_demo_endpoint_scores_latest_executed_app_snapshot_without_saving_it(self):
        client = APIClient()
        client.force_authenticate(user=self.admin)
        activity = SimpleNamespace(
            canino=SimpleNamespace(nombre='Nube'),
            programada_para=timezone.now(),
            estado=ActividadAlimentacion.Estado.REALIZADA,
        )
        earlier = SimpleNamespace(
            actividad_id=42,
            numero_snapshot=1,
            id=100,
            actividad=activity,
            valores={'temporal_offset_minutes': 5.0},
        )
        latest = SimpleNamespace(
            actividad_id=42,
            numero_snapshot=2,
            id=101,
            actividad=activity,
            valores={'temporal_offset_minutes': 75.0},
        )
        before_counts = (
            ModeloAnomalia.objects.count(),
            SnapshotCaracteristicas.objects.count(),
            PuntuacionAnomalia.objects.count(),
        )

        with patch('cantra.views.SnapshotCaracteristicas.objects.filter') as filter_snapshots:
            filter_snapshots.return_value.select_related.return_value.order_by.return_value = [
                earlier,
                latest,
            ]
            with patch(
                'cantra.views.predict_synthetic_snapshots',
                return_value=[{'score': -0.2, 'predicted_anomaly': True}],
            ) as predict_snapshots:
                response = client.get('/api/anomalias/demo/')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['demo_mode'])
        self.assertEqual(response.data['entered_activities_analyzed'], 1)
        self.assertEqual(response.data['entered_activities'][0]['activity_id'], 42)
        self.assertEqual(response.data['entered_activities'][0]['canino_nombre'], 'Nube')
        self.assertTrue(response.data['entered_activities'][0]['predicted_anomaly'])
        predict_snapshots.assert_called_once_with([latest])
        self.assertEqual(before_counts, (
            ModeloAnomalia.objects.count(),
            SnapshotCaracteristicas.objects.count(),
            PuntuacionAnomalia.objects.count(),
        ))

    def test_synthetic_predictor_scores_a_snapshot_with_the_model_schema(self):
        snapshot = SimpleNamespace(
            version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
            valores=dict(zip(FEATURE_NAMES, [1.0, 8.0, 0.0, 200.0, 1.0, 5.0, 5.0])),
        )

        prediction = predict_synthetic_snapshots([snapshot])

        self.assertEqual(len(prediction), 1)
        self.assertEqual(set(prediction[0]), {'score', 'predicted_anomaly'})
        self.assertIsInstance(prediction[0]['score'], float)
        self.assertIsInstance(prediction[0]['predicted_anomaly'], bool)

    def test_demo_endpoint_is_restricted_to_administrators(self):
        client = APIClient()
        client.force_authenticate(user=self.staff)

        response = client.get('/api/anomalias/demo/')

        self.assertEqual(response.status_code, 403)
