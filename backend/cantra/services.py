import hashlib
import json
import logging
import pickle
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils import timezone
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from .models import (
    ActividadAlimentacion,
    CambioActividad,
    Canino,
    Estancia,
    EvaluacionModelo,
    HorarioEstancia,
    HorarioPlan,
    ModeloAnomalia,
    PlanAlimentacion,
    PuntuacionAnomalia,
    RevisionAnomalia,
    SnapshotCaracteristicas,
    VersionPlan,
    VersionHorarioEstancia,
)


ADMIN_GROUP = 'Administrador'
STAFF_GROUP = 'Personal'
logger = logging.getLogger(__name__)


def user_has_role(user, role):
    return bool(user and user.is_authenticated and user.groups.filter(name=role).exists())


def ensure_default_groups():
    Group.objects.get_or_create(name=ADMIN_GROUP)
    Group.objects.get_or_create(name=STAFF_GROUP)


@transaction.atomic
def deactivate_canine(canino, actor):
    canino = Canino.objects.select_for_update().get(pk=canino.pk)
    deactivated_at = timezone.now()
    _cancel_pending_activities(
        ActividadAlimentacion.objects.select_for_update().filter(
            Q(horario_plan__version_plan__plan__canino=canino)
            | Q(version_plan_snapshot__plan__canino=canino)
            | Q(estancia__canino=canino),
            estado=ActividadAlimentacion.Estado.PENDIENTE,
            programada_para__gt=deactivated_at,
        ),
        actor,
    )
    canino.activo = False
    canino.dado_de_baja_en = deactivated_at
    canino.dado_de_baja_por = actor
    canino.save(update_fields=['activo', 'dado_de_baja_en', 'dado_de_baja_por', 'actualizado_en'])
    return canino


def deactivate_restriction(restriction, actor):
    restriction.activa = False
    restriction.desactivada_en = timezone.now()
    restriction.desactivada_por = actor
    restriction.save(update_fields=['activa', 'desactivada_en', 'desactivada_por'])
    return restriction


def _validate_schedule(schedules):
    if not schedules:
        raise ValidationError('El plan debe tener al menos un horario.')
    keys = [(item['dia_semana_iso'], item['hora_local']) for item in schedules]
    if len(keys) != len(set(keys)):
        raise ValidationError('No se permiten horarios duplicados en el mismo día.')


@transaction.atomic
def create_plan(canino, data, schedules, actor):
    _validate_schedule(schedules)
    canino = Canino.objects.select_for_update().get(pk=canino.pk)
    if not canino.activo:
        raise ValidationError('No se puede asignar un plan a un canino inactivo.')
    if PlanAlimentacion.objects.filter(canino=canino).exists():
        raise ValidationError('El canino ya tiene un plan de alimentación.')
    plan = PlanAlimentacion.objects.create(canino=canino)
    _create_plan_version(plan, data, schedules, actor, timezone.localdate())
    return plan


@transaction.atomic
def create_plan_with_stay(canino, plan_data, plan_schedules, stay_data, actor):
    plan = create_plan(canino, plan_data, plan_schedules, actor)
    stay = create_stay(
        canino,
        stay_data['fecha_ingreso'],
        stay_data['fecha_salida'],
        stay_data['horario_general'],
        stay_data.get('excepciones', []),
        actor,
    )
    return plan, stay


@transaction.atomic
def revise_plan(plan, data, schedules, actor):
    _validate_schedule(schedules)
    plan = PlanAlimentacion.objects.select_for_update().get(pk=plan.pk)
    if not plan.activo:
        raise ValidationError('No se puede modificar un plan desactivado.')
    today = timezone.localdate()
    current = (
        VersionPlan.objects.select_for_update()
        .filter(plan=plan, vigente_hasta__isnull=True)
        .order_by('-numero_version')
        .first()
    )
    effective_date = today + timedelta(days=1)
    if current:
        if current.vigente_desde >= effective_date:
            effective_date = current.vigente_desde + timedelta(days=1)
        current.vigente_hasta = effective_date
        current.cerrada_en = timezone.now()
        current.cerrada_por = actor
        current.save()
    _create_plan_version(plan, data, schedules, actor, effective_date)
    return plan


@transaction.atomic
def deactivate_plan(plan, actor):
    plan = PlanAlimentacion.objects.select_for_update().get(pk=plan.pk)
    if not plan.activo:
        raise ValidationError('El plan ya está desactivado.')
    deactivated_at = timezone.now()
    today = timezone.localdate()
    current = (
        VersionPlan.objects.select_for_update()
        .filter(plan=plan, vigente_hasta__isnull=True)
        .order_by('-numero_version')
        .first()
    )
    if current:
        current.vigente_hasta = max(today + timedelta(days=1), current.vigente_desde + timedelta(days=1))
        current.cerrada_en = deactivated_at
        current.cerrada_por = actor
        current.save()
    _cancel_pending_activities(
        ActividadAlimentacion.objects.select_for_update().filter(
            Q(horario_plan__version_plan__plan=plan)
            | Q(version_plan_snapshot__plan=plan),
            estado=ActividadAlimentacion.Estado.PENDIENTE,
            programada_para__gt=deactivated_at,
        ),
        actor,
    )
    plan.activo = False
    plan.save(update_fields=['activo'])
    return plan


def _create_plan_version(plan, data, schedules, actor, effective_date):
    number = (plan.versiones.aggregate(value=Max('numero_version'))['value'] or 0) + 1
    version = VersionPlan.objects.create(
        plan=plan,
        numero_version=number,
        tipo_alimento=data['tipo_alimento'],
        cantidad=data['cantidad'],
        unidad=data['unidad'],
        indicaciones=data.get('indicaciones'),
        indicaciones_desde=data.get('indicaciones_desde'),
        indicaciones_hasta=data.get('indicaciones_hasta'),
        vigente_desde=effective_date,
        creada_por=actor,
    )
    HorarioPlan.objects.bulk_create(
        [
            HorarioPlan(
                version_plan=version,
                dia_semana_iso=item['dia_semana_iso'],
                hora_local=item['hora_local'],
            )
            for item in schedules
        ]
    )
    return version


def _validate_stay_plan(canino, start_date, end_date):
    plan = PlanAlimentacion.objects.select_for_update().filter(
        canino=canino,
        activo=True,
    ).first()
    if plan is None:
        raise ValidationError('El canino necesita un plan de alimentación activo antes de crear una estancia.')

    end_exclusive = end_date + timedelta(days=1)
    versions = plan.versiones.filter(
        vigente_desde__lt=end_exclusive,
    ).filter(
        Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gt=start_date)
    ).order_by('vigente_desde')
    covered_until = start_date
    for version in versions:
        if version.vigente_desde > covered_until:
            break
        if version.vigente_hasta is None or version.vigente_hasta >= end_exclusive:
            return plan
        covered_until = version.vigente_hasta
    raise ValidationError('El plan activo no tiene una versión vigente durante toda la estancia.')


def _validate_stay_schedule(start_date, end_date, general_times, exceptions):
    if not general_times:
        raise ValidationError({'horario_general': 'Configura al menos una comida en el horario general.'})
    if len(general_times) != len(set(general_times)):
        raise ValidationError({'horario_general': 'No se permiten horas generales duplicadas.'})
    exception_dates = [item['fecha'] for item in exceptions]
    if len(exception_dates) != len(set(exception_dates)):
        raise ValidationError({'excepciones': 'Solo puede configurarse una excepción por fecha.'})
    for exception in exceptions:
        if not start_date <= exception['fecha'] <= end_date:
            raise ValidationError({'excepciones': 'Cada excepción debe estar dentro de la estancia.'})
        times = exception['horarios']
        if len(times) != len(set(times)):
            raise ValidationError({'excepciones': 'No se permiten horas duplicadas en un día.'})


def _create_stay_schedule_version(stay, general_times, exceptions, actor, effective_date):
    version = VersionHorarioEstancia.objects.create(
        estancia=stay,
        numero_version=(stay.versiones_horario.aggregate(value=Max('numero_version'))['value'] or 0) + 1,
        vigente_desde=effective_date,
        vigente_hasta=stay.fecha_salida + timedelta(days=1),
        creada_por=actor,
    )
    for hour in general_times:
        HorarioEstancia.objects.create(version_horario=version, hora_local=hour)
    for exception in exceptions:
        exception_date = exception['fecha']
        if exception_date < effective_date:
            continue
        times = exception['horarios']
        if not times:
            HorarioEstancia.objects.create(
                version_horario=version,
                fecha=exception_date,
                hora_local=None,
            )
        else:
            for hour in times:
                HorarioEstancia.objects.create(
                    version_horario=version,
                    fecha=exception_date,
                    hora_local=hour,
                )
    return version


def _cancel_pending_activities(activities, actor):
    changed = []
    for activity in activities:
        before = _activity_audit_snapshot(activity)
        activity.estado = ActividadAlimentacion.Estado.CANCELADA
        activity.cancelada_en = timezone.now()
        activity.cancelada_por = actor
        activity.full_clean()
        activity.save(update_fields=['estado', 'cancelada_en', 'cancelada_por'])
        CambioActividad.objects.create(
            actividad=activity,
            administrador=actor,
            valores_anteriores=before,
            valores_nuevos=_activity_audit_snapshot(activity),
        )
        changed.append(activity)
    return changed


@transaction.atomic
def create_stay(canino, start_date, end_date, general_times, exceptions, actor):
    if end_date < start_date:
        raise ValidationError({'fecha_salida': 'La salida no puede ser anterior al ingreso.'})
    _validate_stay_schedule(start_date, end_date, general_times, exceptions)
    canino = Canino.objects.select_for_update().get(pk=canino.pk)
    if not canino.activo:
        raise ValidationError('No se puede crear una estancia para un canino inactivo.')
    plan = _validate_stay_plan(canino, start_date, end_date)
    stay = Estancia.objects.create(
        canino=canino,
        fecha_ingreso=start_date,
        fecha_salida=end_date,
        creada_por=actor,
    )
    _create_stay_schedule_version(stay, general_times, exceptions, actor, start_date)
    _cancel_pending_activities(
        ActividadAlimentacion.objects.select_for_update().filter(
            horario_plan__version_plan__plan=plan,
            estado=ActividadAlimentacion.Estado.PENDIENTE,
            programada_para__gt=timezone.now(),
        ),
        actor,
    )
    return stay


@transaction.atomic
def revise_stay_schedule(stay, general_times, exceptions, actor):
    _validate_stay_schedule(stay.fecha_ingreso, stay.fecha_salida, general_times, exceptions)
    stay = Estancia.objects.select_for_update().get(pk=stay.pk)
    current = stay.versiones_horario.order_by('-numero_version').first()
    if current is None:
        raise ValidationError('La estancia no tiene una versión de horario.')
    effective_date = max(
        timezone.localdate() + timedelta(days=1),
        stay.fecha_ingreso,
        current.vigente_desde,
    )
    if effective_date > stay.fecha_salida:
        raise ValidationError('No quedan fechas futuras para modificar el horario de esta estancia.')
    current.vigente_hasta = effective_date
    current.save(update_fields=['vigente_hasta'])
    version = _create_stay_schedule_version(
        stay,
        general_times,
        exceptions,
        actor,
        effective_date,
    )
    effective_start = timezone.make_aware(
        datetime.combine(effective_date, datetime.min.time()),
        timezone.get_current_timezone(),
    )
    _cancel_pending_activities(
        ActividadAlimentacion.objects.select_for_update().filter(
            estancia=stay,
            estado=ActividadAlimentacion.Estado.PENDIENTE,
            programada_para__gte=effective_start,
        ),
        actor,
    )
    return version


@transaction.atomic
def generate_activities(for_date=None):
    target_date = for_date or timezone.localdate()
    weekday = target_date.isoweekday()
    plans = list(
        PlanAlimentacion.objects.select_for_update()
        .filter(canino__activo=True, activo=True)
        .order_by('id')
    )
    if not plans:
        return []
    created = []
    for plan in plans:
        has_stays = Estancia.objects.filter(canino=plan.canino).exists()
        if has_stays:
            stay = (
                Estancia.objects.select_for_update()
                .filter(
                    canino=plan.canino,
                    fecha_ingreso__lte=target_date,
                    fecha_salida__gte=target_date,
                )
                .first()
            )
            if stay is None:
                continue
            plan_version = (
                VersionPlan.objects.filter(
                    plan=plan,
                    vigente_desde__lte=target_date,
                )
                .filter(Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gt=target_date))
                .first()
            )
            schedule_version = stay.versiones_horario.filter(
                vigente_desde__lte=target_date,
                vigente_hasta__gt=target_date,
            ).first()
            if plan_version is None or schedule_version is None:
                continue
            day_rows = list(schedule_version.horarios.filter(fecha=target_date))
            schedules = (
                [row.hora_local for row in day_rows if row.hora_local is not None]
                if day_rows
                else list(
                    schedule_version.horarios.filter(
                        fecha__isnull=True,
                    ).values_list('hora_local', flat=True)
                )
            )
            for hour in schedules:
                local = datetime.combine(target_date, hour)
                scheduled_at = timezone.make_aware(local, timezone.get_current_timezone())
                existing = ActividadAlimentacion.objects.filter(
                    estancia=stay,
                    programada_para=scheduled_at,
                ).exclude(estado=ActividadAlimentacion.Estado.CANCELADA).first()
                if existing:
                    continue
                try:
                    with transaction.atomic():
                        activity = ActividadAlimentacion.objects.create(
                            estancia=stay,
                            version_horario=schedule_version,
                            version_plan_snapshot=plan_version,
                            programada_para=scheduled_at,
                        )
                except IntegrityError:
                    if not ActividadAlimentacion.objects.filter(
                        estancia=stay,
                        programada_para=scheduled_at,
                    ).exclude(estado=ActividadAlimentacion.Estado.CANCELADA).exists():
                        raise
                else:
                    created.append(activity)
            continue

        versions = (
            VersionPlan.objects.filter(plan=plan, vigente_desde__lte=target_date)
            .filter(Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gt=target_date))
            .prefetch_related('horarios')
        )
        for version in versions:
            for schedule in version.horarios.filter(dia_semana_iso=weekday):
                local = datetime.combine(target_date, schedule.hora_local)
                scheduled_at = timezone.make_aware(local, timezone.get_current_timezone())
                if ActividadAlimentacion.objects.filter(
                    horario_plan__version_plan__plan=version.plan,
                    programada_para=scheduled_at,
                ).exists():
                    continue
                activity, was_created = ActividadAlimentacion.objects.get_or_create(
                    horario_plan=schedule,
                    programada_para=scheduled_at,
                )
                if was_created:
                    created.append(activity)
    return created


def feature_values(activity):
    scheduled = activity.programada_para
    actual = activity.ejecutada_en
    version = activity.version_plan
    temporal_offset = (
        (actual - scheduled).total_seconds() / 60
        if actual is not None
        else 0.0
    )
    return {
        'weekday': float(scheduled.astimezone(timezone.get_current_timezone()).isoweekday()),
        'scheduled_hour': float(scheduled.astimezone(timezone.get_current_timezone()).hour),
        'scheduled_minute': float(scheduled.astimezone(timezone.get_current_timezone()).minute),
        'planned_quantity': float(version.cantidad),
        'is_executed': float(actual is not None),
        'temporal_offset_minutes': temporal_offset,
        'absolute_temporal_offset_minutes': abs(temporal_offset),
    }


@transaction.atomic
def record_execution(activity, actor, observations='', delay_reason=''):
    activity = ActividadAlimentacion.objects.select_for_update().get(pk=activity.pk)
    if activity.estado != ActividadAlimentacion.Estado.PENDIENTE:
        raise ValidationError('La actividad ya fue ejecutada y no puede registrarse nuevamente.')
    executed_at = timezone.now()
    delayed = executed_at > activity.programada_para
    if delayed and not delay_reason.strip():
        raise ValidationError({'motivo_retraso': 'El motivo es obligatorio para una ejecución tardía.'})
    activity.ejecutada_en = executed_at
    activity.responsable = actor
    activity.observaciones = observations or None
    activity.estado = (
        ActividadAlimentacion.Estado.REALIZADA_CON_RETRASO
        if delayed
        else ActividadAlimentacion.Estado.REALIZADA
    )
    activity.motivo_retraso = delay_reason.strip() if delayed else None
    activity.save()
    snapshot_number = (
        activity.snapshots.aggregate(value=Max('numero_snapshot'))['value'] or 0
    ) + 1
    snapshot = SnapshotCaracteristicas.objects.create(
        actividad=activity,
        numero_snapshot=snapshot_number,
        version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
        valores=feature_values(activity),
    )
    transaction.on_commit(lambda: score_snapshot(snapshot), robust=True)
    return activity


@transaction.atomic
def correct_activity(activity, changes, administrator):
    activity = ActividadAlimentacion.objects.select_for_update().get(pk=activity.pk)
    if activity.estado == ActividadAlimentacion.Estado.CANCELADA:
        raise ValidationError('Una actividad cancelada no puede corregirse.')
    allowed = {
        'programada_para',
        'estado',
        'ejecutada_en',
        'responsable',
        'observaciones',
        'motivo_retraso',
    }
    invalid = set(changes) - allowed
    if invalid:
        raise ValidationError(f'No se pueden corregir estos campos: {", ".join(sorted(invalid))}.')
    if changes.get('estado') == ActividadAlimentacion.Estado.CANCELADA:
        raise ValidationError('Las actividades se cancelan mediante una nueva versión de horario.')
    before = _activity_audit_snapshot(activity)
    for field, value in changes.items():
        setattr(activity, field, value)
    activity.full_clean()
    activity.save()
    after = _activity_audit_snapshot(activity)
    CambioActividad.objects.create(
        actividad=activity,
        administrador=administrator,
        valores_anteriores=before,
        valores_nuevos=after,
    )
    snapshot_number = (
        activity.snapshots.aggregate(value=Max('numero_snapshot'))['value'] or 0
    ) + 1
    snapshot = SnapshotCaracteristicas.objects.create(
        actividad=activity,
        numero_snapshot=snapshot_number,
        version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
        valores=feature_values(activity),
    )
    transaction.on_commit(lambda: score_snapshot(snapshot), robust=True)
    return activity


def _activity_audit_snapshot(activity):
    return {
        'programada_para': activity.programada_para.isoformat(),
        'estado': activity.estado,
        'ejecutada_en': activity.ejecutada_en.isoformat() if activity.ejecutada_en else None,
        'responsable_id': activity.responsable_id,
        'observaciones': activity.observaciones,
        'motivo_retraso': activity.motivo_retraso,
        'horario_plan_id': activity.horario_plan_id,
        'estancia_id': activity.estancia_id,
        'version_horario_id': activity.version_horario_id,
        'version_plan_snapshot_id': activity.version_plan_snapshot_id,
        'cancelada_en': activity.cancelada_en.isoformat() if activity.cancelada_en else None,
        'cancelada_por_id': activity.cancelada_por_id,
    }


def score_snapshot(snapshot):
    model = ModeloAnomalia.objects.filter(activo=True).first()
    if not model:
        return None
    if snapshot.version_esquema != model.version_esquema:
        logger.warning(
            'Skipping anomaly scoring for snapshot %s: schema %s is incompatible with active model %s schema %s.',
            snapshot.pk,
            snapshot.version_esquema,
            model.version,
            model.version_esquema,
        )
        return None
    if model.estado_operativo != ModeloAnomalia.Estado.ACTIVO:
        return None
    existing = PuntuacionAnomalia.objects.filter(snapshot=snapshot, modelo=model).first()
    if existing:
        return existing
    estimator = _load_estimator(model)
    vector = _vector(snapshot.valores, model.preprocesamiento.get('features'))
    score = float(estimator.decision_function(vector.reshape(1, -1))[0])
    return PuntuacionAnomalia.objects.create(
        snapshot=snapshot,
        modelo=model,
        puntuacion=score,
    )


def _snapshot_payload(snapshots):
    return [
        {'snapshot_id': snapshot.id, 'activity_id': snapshot.actividad_id, 'values': snapshot.valores}
        for snapshot in snapshots
    ]


def _snapshot_digest(snapshots):
    return hashlib.sha256(
        json.dumps(_snapshot_payload(snapshots), sort_keys=True).encode()
    ).hexdigest()


def fit_calibrated_isolation_forest(
    training_values,
    calibration_values=None,
    parameters=None,
    target_false_alert_rate=None,
):
    training_values = np.asarray(training_values, dtype=float)
    if training_values.ndim != 2 or training_values.shape[0] < 2:
        raise ValidationError('Isolation Forest requiere al menos dos filas de entrenamiento.')
    if training_values.shape[1] == 0 or not np.isfinite(training_values).all():
        raise ValidationError('El conjunto de entrenamiento debe contener valores numéricos finitos.')

    params = {'n_estimators': 100, 'contamination': 'auto', 'random_state': 42}
    params.update(parameters or {})
    estimator = IsolationForest(**params)
    estimator.fit(training_values)

    if calibration_values is None:
        if target_false_alert_rate is not None:
            raise ValidationError('La tasa objetivo requiere un conjunto de calibración.')
        return estimator, None, np.asarray([], dtype=float)

    calibration_values = np.asarray(calibration_values, dtype=float)
    if (
        calibration_values.ndim != 2
        or calibration_values.shape[0] == 0
        or calibration_values.shape[1] != training_values.shape[1]
        or not np.isfinite(calibration_values).all()
    ):
        raise ValidationError('El conjunto de calibración no coincide con entrenamiento.')
    if target_false_alert_rate is None or not 0 < target_false_alert_rate <= 0.5:
        raise ValidationError('La tasa objetivo debe estar entre 0 y 0.5.')
    calibration_scores = estimator.decision_function(calibration_values)
    threshold = float(np.quantile(calibration_scores, target_false_alert_rate))
    return estimator, threshold, calibration_scores


def _candidate_snapshot_partitions():
    snapshots = SnapshotCaracteristicas.objects.filter(
        version_esquema=ModeloAnomalia.VERSION_ESQUEMA
    ).select_related('actividad').order_by('actividad_id', 'numero_snapshot', 'id')
    latest_by_activity = {}
    for snapshot in snapshots:
        latest_by_activity[snapshot.actividad_id] = snapshot
    representatives = sorted(
        latest_by_activity.values(),
        key=lambda item: (item.calculado_en, item.actividad_id),
    )
    if not representatives:
        return [], [], []
    feature_names = sorted(representatives[0].valores.keys())
    representatives = [
        snapshot for snapshot in representatives
        if sorted(snapshot.valores.keys()) == feature_names
    ]
    minimum_training = settings.CANTRA_ML_MIN_TRAINING_ACTIVITIES
    minimum_calibration = settings.CANTRA_ML_MIN_CALIBRATION_ACTIVITIES
    minimum_test = settings.CANTRA_ML_MIN_TEST_ACTIVITIES
    if len(representatives) < minimum_training + minimum_calibration + minimum_test:
        return representatives, [], []
    test_start = len(representatives) - minimum_test
    calibration_start = test_start - minimum_calibration
    return (
        representatives[:calibration_start],
        representatives[calibration_start:test_start],
        representatives[test_start:],
    )


def train_anomaly_model(version, parameters=None, experimental=False):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,49}', version):
        raise ValidationError(
            'La versión debe tener hasta 50 caracteres alfanuméricos, puntos, guiones o guiones bajos.'
        )
    if ModeloAnomalia.objects.filter(version=version).exists():
        raise ValidationError('Esa versión de modelo ya está registrada.')
    training_snapshots, calibration_snapshots, test_snapshots = _candidate_snapshot_partitions()
    if not training_snapshots:
        raise ValidationError('Se requieren al menos dos snapshots para entrenar Isolation Forest.')
    minimum_training = settings.CANTRA_ML_MIN_TRAINING_ACTIVITIES
    has_partitions = bool(calibration_snapshots and test_snapshots)
    if len(training_snapshots) < minimum_training and not experimental:
        raise ValidationError(
            f'Entrenamiento insuficiente: hay {len(training_snapshots)} actividades '
            f'independientes; se requieren {minimum_training}. Para desarrollo, marque '
            'el entrenamiento experimental. Ese modelo no podrá activarse.'
        )
    feature_names = sorted(training_snapshots[0].valores.keys())
    rows = [
        [float(snapshot.valores[name]) for name in feature_names]
        for snapshot in training_snapshots
    ]
    if len(rows) < 2:
        raise ValidationError('Se requieren al menos dos actividades independientes para el entrenamiento.')
    distinct_training_patterns = len({
        json.dumps(snapshot.valores, sort_keys=True, separators=(',', ':'))
        for snapshot in training_snapshots
    })
    minimum_patterns = settings.CANTRA_ML_MIN_DISTINCT_TRAINING_PATTERNS
    if distinct_training_patterns < minimum_patterns and not experimental:
        raise ValidationError(
            f'Diversidad insuficiente: hay {distinct_training_patterns} patrones distintos; '
            f'se requieren {minimum_patterns}. Para desarrollo, marque el entrenamiento '
            'experimental. Ese modelo no podrá activarse.'
        )
    calibration_values = None
    threshold_method = None
    false_alert_rate = None
    test_scores = []
    params = {'n_estimators': 100, 'contamination': 'auto', 'random_state': 42}
    params.update(parameters or {})
    if has_partitions:
        calibration_values = np.asarray([
            [float(snapshot.valores[name]) for name in feature_names]
            for snapshot in calibration_snapshots
        ], dtype=float)
        false_alert_rate = settings.CANTRA_ML_TARGET_FALSE_ALERT_RATE
        threshold_method = 'calibration_lower_tail_quantile'
    estimator, threshold, calibration_scores = fit_calibrated_isolation_forest(
        np.asarray(rows, dtype=float),
        calibration_values,
        parameters,
        false_alert_rate,
    )
    if has_partitions:
        test_values = np.asarray([
            [float(snapshot.valores[name]) for name in feature_names]
            for snapshot in test_snapshots
        ], dtype=float)
        test_scores = estimator.decision_function(test_values)

    directory = Path(settings.MEDIA_ROOT) / 'models'
    directory.mkdir(parents=True, exist_ok=True)
    artifact = directory / f'{version}-{uuid.uuid4().hex}.pkl'
    with artifact.open('wb') as stream:
        pickle.dump(estimator, stream, protocol=pickle.HIGHEST_PROTOCOL)
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    training_ids = [str(snapshot.id) for snapshot in training_snapshots]
    calibration_ids = [str(snapshot.id) for snapshot in calibration_snapshots]
    test_ids = [str(snapshot.id) for snapshot in test_snapshots]
    previous_model = ModeloAnomalia.objects.filter(activo=True).first()

    try:
        with transaction.atomic():
            model = ModeloAnomalia.objects.create(
                version=version,
                version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                parametros=params,
                preprocesamiento={'features': feature_names},
                umbral=threshold,
                metodo_calibracion=threshold_method,
                tasa_objetivo_alertas=false_alert_rate,
                entrenado_en=timezone.now(),
                artefacto_uri=artifact.relative_to(Path(settings.MEDIA_ROOT)).as_posix(),
                artefacto_sha256=digest,
                conjunto_entrenamiento_uri='snapshot_ids:' + ','.join(training_ids),
                conjunto_entrenamiento_sha256=_snapshot_digest(training_snapshots),
                cantidad_entrenamiento=len(training_snapshots),
                cantidad_actividades_entrenamiento=len(training_snapshots),
                cantidad_patrones_entrenamiento_distintos=distinct_training_patterns,
                conjunto_calibracion_uri=(
                    'snapshot_ids:' + ','.join(calibration_ids) if calibration_ids else None
                ),
                conjunto_calibracion_sha256=(
                    _snapshot_digest(calibration_snapshots) if calibration_snapshots else None
                ),
                cantidad_calibracion=len(calibration_snapshots),
                conjunto_prueba_uri='snapshot_ids:' + ','.join(test_ids) if test_ids else None,
                conjunto_prueba_sha256=_snapshot_digest(test_snapshots) if test_snapshots else None,
                cantidad_prueba=len(test_snapshots),
                estado_ciclo=ModeloAnomalia.Estado.CANDIDATO,
                version_predecesora=previous_model,
                activo=False,
            )
            for snapshot, score in zip(calibration_snapshots, calibration_scores):
                PuntuacionAnomalia.objects.create(
                    snapshot=snapshot,
                    modelo=model,
                    puntuacion=float(score),
                )
            for snapshot, score in zip(test_snapshots, test_scores):
                PuntuacionAnomalia.objects.create(
                    snapshot=snapshot,
                    modelo=model,
                    puntuacion=float(score),
                )
            return model
    except IntegrityError:
        artifact.unlink(missing_ok=True)
        raise


@transaction.atomic
def activate_anomaly_model(model, administrator):
    model = ModeloAnomalia.objects.select_for_update().get(pk=model.pk)
    if model.estado_operativo != ModeloAnomalia.Estado.CANDIDATO:
        raise ValidationError('Solo puede activarse un candidato con datos suficientes y calibración.')
    if not EvaluacionModelo.objects.filter(
        modelo=model,
        metricas_confiables=True,
    ).exists():
        raise ValidationError(
            'El candidato requiere una evaluación con suficientes revisiones y ambas clases '
            'antes de activarse.'
        )
    _load_estimator(model)
    ModeloAnomalia.objects.filter(activo=True).exclude(pk=model.pk).update(
        activo=False,
        estado_ciclo=ModeloAnomalia.Estado.INACTIVO,
    )
    model.activo = True
    model.estado_ciclo = ModeloAnomalia.Estado.ACTIVO
    model.activado_en = timezone.now()
    model.activado_por = administrator
    model.save(update_fields=[
        'activo', 'estado_ciclo', 'activado_en', 'activado_por',
    ])
    return model


def _load_estimator(model):
    model_directory = (Path(settings.MEDIA_ROOT) / 'models').resolve()
    artifact = (Path(settings.MEDIA_ROOT) / model.artefacto_uri).resolve()
    if model_directory not in artifact.parents:
        raise ValidationError('La referencia del artefacto del modelo está fuera del directorio permitido.')
    data = artifact.read_bytes()
    if hashlib.sha256(data).hexdigest() != model.artefacto_sha256:
        raise ValidationError('El artefacto del modelo no coincide con su SHA-256 registrado.')
    return pickle.loads(data)


def _vector(values, feature_names):
    if not feature_names or set(values) != set(feature_names):
        raise ValidationError('El snapshot no coincide con las variables de la versión del modelo.')
    return np.asarray([float(values[name]) for name in feature_names], dtype=float)


def evaluate_anomaly_model(model, test_snapshots):
    test_snapshots = list(test_snapshots)
    if not test_snapshots:
        raise ValidationError('Seleccione al menos un snapshot de prueba.')
    if model.umbral is None:
        raise ValidationError('El modelo aún no tiene un umbral calibrado.')
    if not model.conjunto_entrenamiento_uri or not model.conjunto_entrenamiento_uri.startswith(
        'snapshot_ids:'
    ):
        raise ValidationError(
            'Esta versión no conserva la referencia de entrenamiento y no puede evaluarse sin riesgo de fuga de datos.'
        )
    if not model.conjunto_prueba_uri or not model.conjunto_prueba_uri.startswith('snapshot_ids:'):
        raise ValidationError(
            'Esta versión no conserva un conjunto de prueba reservado y no puede evaluarse sin riesgo de fuga de datos.'
        )
    training_ids = set(model.conjunto_entrenamiento_uri.removeprefix('snapshot_ids:').split(','))
    declared_test_ids = set(
        model.conjunto_prueba_uri.removeprefix('snapshot_ids:').split(',')
    ) - {''}
    if not declared_test_ids:
        raise ValidationError(
            'El modelo no tiene snapshots registrados en su conjunto de prueba reservado.'
        )
    test_ids = {str(snapshot.id) for snapshot in test_snapshots}
    if len(test_ids) != len(test_snapshots):
        raise ValidationError('El conjunto de prueba contiene snapshots duplicados.')
    if training_ids.intersection(test_ids):
        raise ValidationError(
            'El conjunto de prueba no puede incluir snapshots utilizados para entrenar este modelo.'
        )
    calibration_ids = set(
        (model.conjunto_calibracion_uri or '').removeprefix('snapshot_ids:').split(',')
    ) - {''}
    if calibration_ids.intersection(test_ids):
        raise ValidationError('El conjunto de prueba no puede incluir snapshots de calibración.')
    training_activity_ids = set(
        SnapshotCaracteristicas.objects.filter(pk__in=training_ids)
        .values_list('actividad_id', flat=True)
    )
    calibration_activity_ids = set(
        SnapshotCaracteristicas.objects.filter(pk__in=calibration_ids)
        .values_list('actividad_id', flat=True)
    )
    test_activity_ids = {snapshot.actividad_id for snapshot in test_snapshots}
    if len(test_activity_ids) != len(test_snapshots):
        raise ValidationError(
            'El conjunto de prueba debe contener como máximo un snapshot por actividad.'
        )
    if training_activity_ids.intersection(test_activity_ids) or calibration_activity_ids.intersection(
        test_activity_ids
    ):
        raise ValidationError(
            'Una actividad de prueba ya aparece en entrenamiento o calibración.'
        )
    if not test_ids.issubset(declared_test_ids):
        raise ValidationError('Solo se pueden evaluar snapshots del conjunto de prueba reservado.')

    entries = []
    for snapshot in test_snapshots:
        try:
            review = snapshot.puntuaciones.get(modelo=model).revision
        except (PuntuacionAnomalia.DoesNotExist, RevisionAnomalia.DoesNotExist) as exc:
            raise ValidationError(
                f'El snapshot {snapshot.pk} no tiene puntuación y revisión para este modelo.'
            ) from exc
        entries.append((snapshot, review))
    estimator = _load_estimator(model)
    y_true = [int(review.decision == RevisionAnomalia.Decision.CONFIRMADA) for _, review in entries]
    scores = []
    for snapshot, _ in entries:
        if snapshot.version_esquema != model.version_esquema:
            raise ValidationError('El snapshot y el modelo usan versiones de esquema distintas.')
        scores.append(float(estimator.decision_function(_vector(
            snapshot.valores,
            model.preprocesamiento.get('features'),
        ).reshape(1, -1))[0]))
    y_pred = [int(score < model.umbral) for score in scores]
    labels = set(y_true)
    metrics_reliable = (
        len(entries) >= settings.CANTRA_ML_MIN_EVALUATION_LABELS
        and labels == {0, 1}
    )
    metrics = {
        'precision_score': precision_score(y_true, y_pred, zero_division=0) if entries else None,
        'recall': recall_score(y_true, y_pred, zero_division=0) if entries else None,
        'f1_score': f1_score(y_true, y_pred, zero_division=0) if entries else None,
        'balanced_accuracy': balanced_accuracy_score(y_true, y_pred) if entries else None,
        'roc_auc': roc_auc_score(y_true, [-score for score in scores]) if labels == {0, 1} else None,
    }
    if entries:
        true_negative, false_positive, false_negative, true_positive = confusion_matrix(
            y_true,
            y_pred,
            labels=[0, 1],
        ).ravel()
    else:
        true_negative = false_positive = false_negative = true_positive = None
    payload = [
        {'snapshot_id': snapshot.id, 'label': int(review.decision == RevisionAnomalia.Decision.CONFIRMADA)}
        for snapshot, review in entries
    ]
    serialized = json.dumps(payload, sort_keys=True).encode()
    return EvaluacionModelo.objects.create(
        modelo=model,
        conjunto_prueba_uri='snapshot_ids:' + ','.join(str(snapshot.id) for snapshot in test_snapshots),
        conjunto_prueba_sha256=hashlib.sha256(serialized).hexdigest(),
        cantidad_registros=len(test_snapshots),
        cantidad_etiquetados=len(entries),
        metricas_confiables=metrics_reliable,
        motivo_confiabilidad=(
            'Muestra suficiente con ambas clases.'
            if metrics_reliable
            else (
                f'Se requieren al menos {settings.CANTRA_ML_MIN_EVALUATION_LABELS} '
                'revisiones y ejemplos de ambas clases.'
            )
        ),
        true_positive=true_positive,
        false_positive=false_positive,
        true_negative=true_negative,
        false_negative=false_negative,
        **metrics,
    )


@transaction.atomic
def review_anomaly(score, decision, comment, actor):
    score = PuntuacionAnomalia.objects.select_for_update().get(pk=score.pk)
    is_candidate_test_sample = (
        score.modelo.estado_ciclo == ModeloAnomalia.Estado.CANDIDATO
        and str(score.snapshot_id) in set(
            (score.modelo.conjunto_prueba_uri or '')
            .removeprefix('snapshot_ids:')
            .split(',')
        )
    )
    if not is_candidate_test_sample and score.clasificacion != 'posible_anomalia':
        raise ValidationError('Solo se revisan puntuaciones clasificadas como posibles anomalías.')
    if RevisionAnomalia.objects.filter(puntuacion=score).exists():
        raise ValidationError('Esta puntuación ya fue revisada.')
    return RevisionAnomalia.objects.create(
        puntuacion=score,
        decision=decision,
        comentario=comment,
        revisada_por=actor,
    )
