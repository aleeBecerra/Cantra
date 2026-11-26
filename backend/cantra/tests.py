from datetime import time, timedelta
from decimal import Decimal
from io import StringIO
from tempfile import TemporaryDirectory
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
    create_plan,
    deactivate_plan,
    generate_activities,
    evaluate_anomaly_model,
    record_execution,
    create_stay,
    revise_plan,
    revise_stay_schedule,
    train_anomaly_model,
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

        deactivate_plan(plan, self.admin)

        plan.refresh_from_db()
        self.assertFalse(plan.activo)
        self.assertEqual(self.generate_for_canine(target + timedelta(days=1)), [])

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
        )

        with self.assertRaisesMessage(ValidationError, 'no puede incluir snapshots'):
            evaluate_anomaly_model(model, [snapshot])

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
            parametros={'n_estimators': 100},
            preprocesamiento={'features': ['feature']},
            entrenado_en=timezone.now(),
            artefacto_uri='models/test.pkl',
            artefacto_sha256='c' * 64,
            conjunto_entrenamiento_uri=f'snapshot_ids:{training_snapshot.id}',
            conjunto_entrenamiento_sha256='d' * 64,
            cantidad_entrenamiento=1,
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
                model = train_anomaly_model('test-training')

        self.assertEqual(model.cantidad_entrenamiento, 2)
        self.assertEqual(
            set(model.conjunto_entrenamiento_uri.removeprefix('snapshot_ids:').split(',')),
            {str(snapshot.id) for snapshot in snapshots},
        )
        self.assertEqual(len(model.conjunto_entrenamiento_sha256), 64)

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
    def test_stay_api_enforces_admin_writes_and_persists_empty_day_exception(self):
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
        self.assertEqual(client.post('/api/estancias/', payload, format='json').status_code, 403)
        self.assertEqual(client.get('/api/estancias/').status_code, 200)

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
    def test_plan_and_initial_stay_can_be_created_atomically_by_the_api(self):
        today = timezone.localdate()
        start = today + timedelta(days=1)
        canine = Canino.objects.create(nombre=f'Kira-{uuid4().hex[:8]}')
        admin_group, _ = Group.objects.get_or_create(name='Administrador')
        self.admin.groups.add(admin_group)
        client = APIClient()
        client.force_authenticate(user=self.admin)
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
        self.assertEqual(response.data['estancia']['canino'], canine.id)
        self.assertEqual(
            response.data['estancia']['versiones_horario'][0]['excepciones'][0]['horarios'],
            [],
        )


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
