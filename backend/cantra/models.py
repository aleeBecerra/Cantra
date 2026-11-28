import math
import re
from datetime import timedelta

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Func, Q, Value
from django.utils import timezone


class Canino(models.Model):
    codigo_identificacion = models.CharField(max_length=50, unique=True, null=True, blank=True)
    nombre = models.CharField(max_length=120)
    peso_kg = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    dado_de_baja_en = models.DateTimeField(null=True, blank=True)
    dado_de_baja_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='caninos_dados_de_baja',
    )

    class Meta:
        db_table = 'canino'
        ordering = ['nombre', 'id']
        constraints = [
            models.CheckConstraint(
                condition=Q(peso_kg__isnull=True) | Q(peso_kg__gt=0),
                name='canino_peso_positivo',
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        activo=True,
                        dado_de_baja_en__isnull=True,
                        dado_de_baja_por__isnull=True,
                    )
                    | Q(
                        activo=False,
                        dado_de_baja_en__isnull=False,
                        dado_de_baja_por__isnull=False,
                    )
                ),
                name='canino_baja_consistente',
            ),
        ]

    def __str__(self):
        return self.nombre


class RestriccionCanina(models.Model):
    class Tipo(models.TextChoices):
        ALERGIA = 'alergia', 'Alergia'
        RESTRICCION = 'restriccion_permanente', 'Restricción permanente'

    canino = models.ForeignKey(
        Canino,
        on_delete=models.PROTECT,
        related_name='restricciones',
    )
    tipo = models.CharField(max_length=30, choices=Tipo.choices)
    descripcion = models.TextField()
    creado_en = models.DateTimeField(auto_now_add=True)
    activa = models.BooleanField(default=True)
    desactivada_en = models.DateTimeField(null=True, blank=True)
    desactivada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='restricciones_desactivadas',
    )

    class Meta:
        db_table = 'restriccion_canina'
        ordering = ['tipo', 'id']
        constraints = [
            models.CheckConstraint(
                condition=Q(tipo__in=['alergia', 'restriccion_permanente']),
                name='restriccion_tipo_valido',
            ),
            models.CheckConstraint(
                condition=~Q(descripcion=''),
                name='restriccion_descripcion_no_vacia',
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        activa=True,
                        desactivada_en__isnull=True,
                        desactivada_por__isnull=True,
                    )
                    | Q(
                        activa=False,
                        desactivada_en__isnull=False,
                        desactivada_por__isnull=False,
                    )
                ),
                name='restriccion_desactivacion_consistente',
            ),
        ]

    def clean(self):
        super().clean()
        if not self.descripcion.strip():
            raise ValidationError({'descripcion': 'La descripción no puede estar vacía.'})


class PlanAlimentacion(models.Model):
    canino = models.OneToOneField(
        Canino,
        on_delete=models.PROTECT,
        related_name='plan_alimentacion',
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = 'plan_alimentacion'

    def __str__(self):
        return f'Plan de {self.canino}'

    def delete(self, *args, **kwargs):
        raise ValidationError('Los planes se desactivan cerrando su versión vigente; no se eliminan.')


class Estancia(models.Model):
    canino = models.ForeignKey(
        Canino,
        on_delete=models.PROTECT,
        related_name='estancias',
    )
    fecha_ingreso = models.DateField()
    fecha_salida = models.DateField()
    creada_en = models.DateTimeField(auto_now_add=True)
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='estancias_creadas',
    )

    class Meta:
        db_table = 'estancia'
        ordering = ['fecha_ingreso', 'id']
        constraints = [
            models.CheckConstraint(
                condition=Q(fecha_salida__gte=F('fecha_ingreso')),
                name='estancia_fechas_validas',
            ),
            ExclusionConstraint(
                name='estancia_canino_sin_solapamiento',
                expressions=[
                    ('canino', RangeOperators.EQUAL),
                    (
                        Func(
                            F('fecha_ingreso'),
                            F('fecha_salida'),
                            Value('[]'),
                            function='DATERANGE',
                            output_field=DateRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
            ),
        ]

    def clean(self):
        super().clean()
        if self.fecha_salida and self.fecha_ingreso and self.fecha_salida < self.fecha_ingreso:
            raise ValidationError({'fecha_salida': 'La salida no puede ser anterior al ingreso.'})
        if self.canino_id and not self.canino.activo:
            raise ValidationError({'canino': 'No se puede crear una estancia para un canino inactivo.'})
        if self.pk:
            old = type(self).objects.get(pk=self.pk)
            if old.canino_id != self.canino_id or (
                old.fecha_ingreso != self.fecha_ingreso
                or old.fecha_salida != self.fecha_salida
            ):
                raise ValidationError('Las fechas de una estancia registrada son inmutables.')

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Las estancias se conservan como historial.')


class VersionPlan(models.Model):
    plan = models.ForeignKey(
        PlanAlimentacion,
        on_delete=models.PROTECT,
        related_name='versiones',
    )
    numero_version = models.PositiveIntegerField()
    tipo_alimento = models.TextField()
    cantidad = models.DecimalField(max_digits=10, decimal_places=3)
    unidad = models.CharField(max_length=30)
    indicaciones = models.TextField(null=True, blank=True)
    indicaciones_desde = models.DateField(null=True, blank=True)
    indicaciones_hasta = models.DateField(null=True, blank=True)
    vigente_desde = models.DateField()
    vigente_hasta = models.DateField(null=True, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='versiones_plan_creadas',
    )
    cerrada_en = models.DateTimeField(null=True, blank=True)
    cerrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='versiones_plan_cerradas',
    )

    class Meta:
        db_table = 'version_plan'
        ordering = ['plan_id', 'numero_version']
        constraints = [
            models.UniqueConstraint(
                fields=['plan', 'numero_version'],
                name='version_plan_numero_unico',
            ),
            models.CheckConstraint(
                condition=Q(vigente_hasta__isnull=True)
                | Q(vigente_desde__lt=F('vigente_hasta')),
                name='version_plan_vigencia_positiva',
            ),
            models.CheckConstraint(
                condition=Q(indicaciones_hasta__isnull=True)
                | (
                    Q(indicaciones_desde__isnull=False)
                    & Q(indicaciones_desde__lt=F('indicaciones_hasta'))
                ),
                name='version_plan_indicaciones_vigencia',
            ),
            models.CheckConstraint(
                condition=Q(cantidad__gt=0),
                name='version_plan_cantidad_positiva',
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        vigente_hasta__isnull=True,
                        cerrada_en__isnull=True,
                        cerrada_por__isnull=True,
                    )
                    | Q(
                        vigente_hasta__isnull=False,
                        cerrada_en__isnull=False,
                        cerrada_por__isnull=False,
                    )
                ),
                name='version_plan_cierre_consistente',
            ),
            ExclusionConstraint(
                name='version_plan_sin_solapamiento',
                expressions=[
                    ('plan', RangeOperators.EQUAL),
                    (
                        Func(
                            F('vigente_desde'),
                            F('vigente_hasta'),
                            Value('[)'),
                            function='DATERANGE',
                            output_field=DateRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
            ),
        ]

    def clean(self):
        super().clean()
        if self.cantidad is not None and self.cantidad <= 0:
            raise ValidationError({'cantidad': 'La cantidad debe ser mayor que cero.'})
        if self.vigente_hasta and self.vigente_hasta <= self.vigente_desde:
            raise ValidationError({'vigente_hasta': 'Debe ser posterior al inicio de vigencia.'})
        if self.indicaciones_hasta and (
            not self.indicaciones_desde or self.indicaciones_hasta <= self.indicaciones_desde
        ):
            raise ValidationError({'indicaciones_hasta': 'El intervalo de indicaciones no es válido.'})
        if self.pk:
            old = type(self).objects.get(pk=self.pk)
            immutable_fields = (
                'plan_id',
                'numero_version',
                'tipo_alimento',
                'cantidad',
                'unidad',
                'indicaciones',
                'indicaciones_desde',
                'indicaciones_hasta',
                'vigente_desde',
                'creada_por_id',
            )
            if any(getattr(old, field) != getattr(self, field) for field in immutable_fields):
                raise ValidationError('Los datos funcionales de una versión de plan son inmutables.')
            if old.vigente_hasta is not None and (
                old.vigente_hasta != self.vigente_hasta
                or old.cerrada_en != self.cerrada_en
                or old.cerrada_por_id != self.cerrada_por_id
            ):
                raise ValidationError('Una versión cerrada no puede reabrirse ni volver a cerrarse.')
            if old.vigente_hasta is None and self.vigente_hasta is not None:
                if self.cerrada_en is None or self.cerrada_por_id is None:
                    raise ValidationError('Cerrar una versión requiere fecha y responsable.')
                if self.vigente_hasta <= old.vigente_desde:
                    raise ValidationError('La fecha de cierre debe ser posterior al inicio.')

    def save(self, *args, **kwargs):
        if self.pk:
            self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def vigente(self):
        from django.utils import timezone

        hoy = timezone.localdate()
        return self.vigente_desde <= hoy and (
            self.vigente_hasta is None or hoy < self.vigente_hasta
        )

    def __str__(self):
        return f'{self.plan} v{self.numero_version}'

    def delete(self, *args, **kwargs):
        raise ValidationError('Las versiones del plan se conservan como historial.')


class VersionHorarioEstancia(models.Model):
    estancia = models.ForeignKey(
        Estancia,
        on_delete=models.PROTECT,
        related_name='versiones_horario',
    )
    numero_version = models.PositiveIntegerField()
    vigente_desde = models.DateField()
    vigente_hasta = models.DateField()
    creada_en = models.DateTimeField(auto_now_add=True)
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='horarios_estancia_creados',
    )

    class Meta:
        db_table = 'version_horario_estancia'
        ordering = ['estancia_id', 'numero_version']
        constraints = [
            models.UniqueConstraint(
                fields=['estancia', 'numero_version'],
                name='horario_estancia_version_unica',
            ),
            models.CheckConstraint(
                condition=Q(vigente_desde__lte=F('vigente_hasta')),
                name='horario_estancia_vigencia_no_negativa',
            ),
            ExclusionConstraint(
                name='horario_estancia_version_sin_solapamiento',
                expressions=[
                    ('estancia', RangeOperators.EQUAL),
                    (
                        Func(
                            F('vigente_desde'),
                            F('vigente_hasta'),
                            Value('[)'),
                            function='DATERANGE',
                            output_field=DateRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
            ),
        ]

    def clean(self):
        super().clean()
        if self.estancia_id and self.vigente_desde and self.vigente_hasta:
            if (
                self.vigente_desde < self.estancia.fecha_ingreso
                or self.vigente_hasta > self.estancia.fecha_salida + timedelta(days=1)
            ):
                raise ValidationError('La versión de horario debe quedar dentro de la estancia.')
        if self.pk:
            old = type(self).objects.get(pk=self.pk)
            if any(
                getattr(old, field) != getattr(self, field)
                for field in ('estancia_id', 'numero_version', 'vigente_desde', 'creada_por_id')
            ):
                raise ValidationError('Los datos de una versión de horario son inmutables.')
            if old.vigente_hasta != self.vigente_hasta:
                estancia_end = old.estancia.fecha_salida + timedelta(days=1)
                if old.vigente_hasta != estancia_end:
                    raise ValidationError('Una versión de horario cerrada no puede modificarse.')
                if not old.vigente_desde <= self.vigente_hasta < old.vigente_hasta:
                    raise ValidationError('La fecha de cierre debe quedar dentro de la vigencia.')

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Las versiones de horario se conservan como historial.')


class HorarioEstancia(models.Model):
    version_horario = models.ForeignKey(
        VersionHorarioEstancia,
        on_delete=models.PROTECT,
        related_name='horarios',
    )
    fecha = models.DateField(null=True, blank=True)
    hora_local = models.TimeField(null=True, blank=True)

    class Meta:
        db_table = 'horario_estancia'
        ordering = ['fecha', 'hora_local', 'id']
        constraints = [
            models.CheckConstraint(
                condition=Q(fecha__isnull=True, hora_local__isnull=False)
                | Q(fecha__isnull=False),
                name='horario_estancia_fila_valida',
            ),
            models.UniqueConstraint(
                fields=['version_horario', 'hora_local'],
                condition=Q(fecha__isnull=True),
                name='horario_estancia_general_unico',
            ),
            models.UniqueConstraint(
                fields=['version_horario', 'fecha', 'hora_local'],
                condition=Q(fecha__isnull=False, hora_local__isnull=False),
                name='horario_estancia_fecha_hora_unicos',
            ),
            models.UniqueConstraint(
                fields=['version_horario', 'fecha'],
                condition=Q(fecha__isnull=False, hora_local__isnull=True),
                name='horario_estancia_dia_vacio_unico',
            ),
        ]

    def clean(self):
        super().clean()
        if self.version_horario_id and self.fecha:
            estancia = self.version_horario.estancia
            if not estancia.fecha_ingreso <= self.fecha <= estancia.fecha_salida:
                raise ValidationError({'fecha': 'La excepción debe quedar dentro de la estancia.'})
            if not (
                self.version_horario.vigente_desde
                <= self.fecha
                < self.version_horario.vigente_hasta
            ):
                raise ValidationError({'fecha': 'La excepción debe quedar dentro de la versión de horario.'})
            conflicting = type(self).objects.filter(
                version_horario_id=self.version_horario_id,
                fecha=self.fecha,
            )
            if self.pk:
                conflicting = conflicting.exclude(pk=self.pk)
            if self.hora_local is None and conflicting.exists():
                raise ValidationError('Un día sin comidas no puede incluir horarios adicionales.')
            if self.hora_local is not None and conflicting.filter(hora_local__isnull=True).exists():
                raise ValidationError('El día ya está configurado como sin comidas.')
        if self.pk:
            raise ValidationError('Los horarios de estancia son inmutables; cree una nueva versión.')

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Los horarios de estancia se conservan como historial.')


class HorarioPlan(models.Model):
    class Dia(models.IntegerChoices):
        LUNES = 1, 'Lunes'
        MARTES = 2, 'Martes'
        MIERCOLES = 3, 'Miércoles'
        JUEVES = 4, 'Jueves'
        VIERNES = 5, 'Viernes'
        SABADO = 6, 'Sábado'
        DOMINGO = 7, 'Domingo'

    version_plan = models.ForeignKey(
        VersionPlan,
        on_delete=models.PROTECT,
        related_name='horarios',
    )
    dia_semana_iso = models.PositiveSmallIntegerField(choices=Dia.choices)
    hora_local = models.TimeField()

    class Meta:
        db_table = 'horario_plan'
        ordering = ['dia_semana_iso', 'hora_local']
        constraints = [
            models.UniqueConstraint(
                fields=['version_plan', 'dia_semana_iso', 'hora_local'],
                name='horario_version_dia_hora_unicos',
            ),
            models.CheckConstraint(
                condition=Q(dia_semana_iso__gte=1, dia_semana_iso__lte=7),
                name='horario_dia_iso_valido',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Los horarios son inmutables; cree una nueva versión del plan.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Los horarios no se eliminan; cree una nueva versión del plan.')


class ActividadAlimentacion(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        REALIZADA = 'realizada', 'Realizada'
        REALIZADA_CON_RETRASO = 'realizada_con_retraso', 'Realizada con retraso'
        CANCELADA = 'cancelada', 'Cancelada'

    horario_plan = models.ForeignKey(
        HorarioPlan,
        on_delete=models.PROTECT,
        related_name='actividades',
        null=True,
        blank=True,
    )
    estancia = models.ForeignKey(
        Estancia,
        on_delete=models.PROTECT,
        related_name='actividades',
        null=True,
        blank=True,
    )
    version_horario = models.ForeignKey(
        VersionHorarioEstancia,
        on_delete=models.PROTECT,
        related_name='actividades',
        null=True,
        blank=True,
    )
    version_plan_snapshot = models.ForeignKey(
        VersionPlan,
        on_delete=models.PROTECT,
        related_name='actividades_estancia',
        null=True,
        blank=True,
    )
    programada_para = models.DateTimeField()
    estado = models.CharField(max_length=24, choices=Estado.choices, default=Estado.PENDIENTE)
    ejecutada_en = models.DateTimeField(null=True, blank=True)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='actividades_responsable',
    )
    observaciones = models.TextField(null=True, blank=True)
    motivo_retraso = models.TextField(null=True, blank=True)
    cancelada_en = models.DateTimeField(null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='actividades_canceladas',
    )
    generada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'actividad_alimentacion'
        ordering = ['programada_para', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['horario_plan', 'programada_para'],
                name='actividad_horario_instante_unico',
            ),
            models.UniqueConstraint(
                fields=['estancia', 'programada_para'],
                condition=Q(estancia__isnull=False) & ~Q(estado='cancelada'),
                name='actividad_estancia_instante_activo_unico',
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        horario_plan__isnull=False,
                        estancia__isnull=True,
                        version_horario__isnull=True,
                        version_plan_snapshot__isnull=True,
                    )
                    | Q(
                        horario_plan__isnull=True,
                        estancia__isnull=False,
                        version_horario__isnull=False,
                        version_plan_snapshot__isnull=False,
                    )
                ),
                name='actividad_origen_programacion_consistente',
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        estado='pendiente',
                        ejecutada_en__isnull=True,
                        responsable__isnull=True,
                        motivo_retraso__isnull=True,
                        cancelada_en__isnull=True,
                        cancelada_por__isnull=True,
                    )
                    | Q(
                        estado='realizada',
                        ejecutada_en__isnull=False,
                        responsable__isnull=False,
                        ejecutada_en__lte=F('programada_para'),
                        motivo_retraso__isnull=True,
                        cancelada_en__isnull=True,
                        cancelada_por__isnull=True,
                    )
                    | Q(
                        estado='realizada_con_retraso',
                        ejecutada_en__isnull=False,
                        responsable__isnull=False,
                        ejecutada_en__gt=F('programada_para'),
                        motivo_retraso__regex=r'\S',
                        cancelada_en__isnull=True,
                        cancelada_por__isnull=True,
                    )
                    | Q(
                        estado='cancelada',
                        ejecutada_en__isnull=True,
                        responsable__isnull=True,
                        motivo_retraso__isnull=True,
                        cancelada_en__isnull=False,
                        cancelada_por__isnull=False,
                    )
                ),
                name='actividad_estado_ejecucion_consistente',
            ),
        ]
        indexes = [
            models.Index(fields=['estado', 'programada_para'], name='actividad_estado_hora_idx'),
            models.Index(fields=['programada_para'], name='actividad_programada_idx'),
        ]

    @property
    def canino(self):
        if self.estancia_id:
            return self.estancia.canino
        return self.horario_plan.version_plan.plan.canino

    @property
    def version_plan(self):
        if self.version_plan_snapshot_id:
            return self.version_plan_snapshot
        return self.horario_plan.version_plan

    @property
    def dia_semana_iso(self):
        return timezone.localtime(self.programada_para).isoweekday()

    @property
    def hora_local(self):
        return timezone.localtime(self.programada_para).time().replace(tzinfo=None)

    @property
    def categoria_panel(self):
        from django.utils import timezone

        if self.estado == self.Estado.CANCELADA:
            return 'cancelada'
        if self.estado == self.Estado.REALIZADA:
            return 'realizada'
        if self.estado == self.Estado.REALIZADA_CON_RETRASO:
            return 'retrasada'
        if self.programada_para < timezone.now():
            return 'retrasada'
        return 'pendiente'

    @property
    def minutos_retraso_operativo(self):
        if self.estado == self.Estado.PENDIENTE:
            reference = timezone.now()
        elif self.estado == self.Estado.REALIZADA_CON_RETRASO:
            reference = self.ejecutada_en
        else:
            return 0.0
        if reference is None:
            return 0.0
        return max(0.0, (reference - self.programada_para).total_seconds() / 60)

    @property
    def alerta_operativa_retraso(self):
        if self.estado == self.Estado.CANCELADA:
            return False
        return self.minutos_retraso_operativo >= settings.CANTRA_OPERATIONAL_DELAY_MINUTES


class CambioActividad(models.Model):
    actividad = models.ForeignKey(
        ActividadAlimentacion,
        on_delete=models.PROTECT,
        related_name='cambios_auditados',
    )
    administrador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='cambios_actividad',
    )
    cambiado_en = models.DateTimeField(auto_now_add=True)
    valores_anteriores = models.JSONField()
    valores_nuevos = models.JSONField()

    class Meta:
        db_table = 'cambio_actividad'
        ordering = ['-cambiado_en', '-id']

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Los eventos de auditoría son inmutables.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Los eventos de auditoría no se eliminan.')


class SnapshotCaracteristicas(models.Model):
    actividad = models.ForeignKey(
        ActividadAlimentacion,
        on_delete=models.PROTECT,
        related_name='snapshots',
    )
    numero_snapshot = models.PositiveIntegerField()
    version_esquema = models.CharField(max_length=50)
    valores = models.JSONField()
    calculado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'snapshot_caracteristicas'
        ordering = ['actividad_id', 'numero_snapshot']
        constraints = [
            models.UniqueConstraint(
                fields=['actividad', 'numero_snapshot'],
                name='snapshot_actividad_numero_unico',
            ),
            models.CheckConstraint(
                condition=Q(numero_snapshot__gt=0),
                name='snapshot_numero_positivo',
            ),
        ]

    def clean(self):
        super().clean()
        if not isinstance(self.valores, dict) or not self.valores:
            raise ValidationError({'valores': 'Se requiere un objeto de características no vacío.'})
        if any(
            not isinstance(value, (int, float)) or isinstance(value, bool)
            for value in self.valores.values()
        ):
            raise ValidationError({'valores': 'Todas las características deben ser numéricas.'})
        if any(
            not math.isfinite(float(value))
            for value in self.valores.values()
        ):
            raise ValidationError({'valores': 'Las características deben ser valores finitos.'})

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Los snapshots de características son inmutables.')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Los snapshots no se eliminan.')


class ModeloAnomalia(models.Model):
    VERSION_ESQUEMA_LEGACY = 'cantra-v1'
    VERSION_ESQUEMA_SIGNED_OFFSET = 'cantra-v2'
    VERSION_ESQUEMA_SIGNED_MAGNITUDE = 'cantra-v3'
    VERSION_ESQUEMA = 'cantra-v4'

    class Estado(models.TextChoices):
        CANDIDATO = 'candidato', 'Candidato'
        ACTIVO = 'activo', 'Activo'
        INACTIVO = 'inactivo', 'Inactivo'

    version = models.CharField(max_length=50, unique=True)
    algoritmo = models.CharField(max_length=30, default='IsolationForest')
    metodo_puntuacion = models.CharField(max_length=30, default='decision_function')
    version_esquema = models.CharField(max_length=50, default=VERSION_ESQUEMA_LEGACY)
    parametros = models.JSONField(default=dict)
    preprocesamiento = models.JSONField(default=dict)
    umbral = models.FloatField(default=0.0, null=True, blank=True)
    metodo_calibracion = models.CharField(max_length=50, null=True, blank=True)
    tasa_objetivo_alertas = models.FloatField(null=True, blank=True)
    entrenado_en = models.DateTimeField()
    artefacto_uri = models.TextField()
    artefacto_sha256 = models.CharField(max_length=64)
    conjunto_entrenamiento_uri = models.TextField(null=True, blank=True)
    conjunto_entrenamiento_sha256 = models.CharField(max_length=64, null=True, blank=True)
    cantidad_entrenamiento = models.PositiveIntegerField(null=True, blank=True)
    cantidad_actividades_entrenamiento = models.PositiveIntegerField(null=True, blank=True)
    cantidad_patrones_entrenamiento_distintos = models.PositiveIntegerField(null=True, blank=True)
    conjunto_calibracion_uri = models.TextField(null=True, blank=True)
    conjunto_calibracion_sha256 = models.CharField(max_length=64, null=True, blank=True)
    cantidad_calibracion = models.PositiveIntegerField(null=True, blank=True)
    conjunto_prueba_uri = models.TextField(null=True, blank=True)
    conjunto_prueba_sha256 = models.CharField(max_length=64, null=True, blank=True)
    cantidad_prueba = models.PositiveIntegerField(null=True, blank=True)
    estado_ciclo = models.CharField(
        max_length=12,
        choices=Estado.choices,
        null=True,
        blank=True,
    )
    version_predecesora = models.ForeignKey(
        'self',
        on_delete=models.PROTECT,
        related_name='versiones_derivadas',
        null=True,
        blank=True,
    )
    activado_en = models.DateTimeField(null=True, blank=True)
    activado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='modelos_anomalia_activados',
        null=True,
        blank=True,
    )
    activo = models.BooleanField(default=False)

    class Meta:
        db_table = 'modelo_anomalia'
        ordering = ['-entrenado_en', '-id']
        constraints = [
            models.CheckConstraint(
                condition=Q(algoritmo='IsolationForest'),
                name='modelo_algoritmo_isolation_forest',
            ),
            models.CheckConstraint(
                condition=Q(metodo_puntuacion='decision_function'),
                name='modelo_metodo_decision_function',
            ),
            models.UniqueConstraint(
                fields=['activo'],
                condition=Q(activo=True),
                name='modelo_unico_activo',
            ),
        ]

    def clean(self):
        super().clean()
        if self.umbral is not None and not math.isfinite(self.umbral):
            raise ValidationError({'umbral': 'El umbral debe ser un valor finito.'})
        if self.tasa_objetivo_alertas is not None and not (
            0 < self.tasa_objetivo_alertas <= 0.5
        ):
            raise ValidationError({
                'tasa_objetivo_alertas': 'La tasa debe ser mayor que 0 y como máximo 0.5.',
            })
        if not re.fullmatch(r'[0-9a-f]{64}', self.artefacto_sha256 or ''):
            raise ValidationError({'artefacto_sha256': 'Se requiere un SHA-256 hexadecimal válido.'})
        training_fields = (
            self.conjunto_entrenamiento_uri,
            self.conjunto_entrenamiento_sha256,
            self.cantidad_entrenamiento,
        )
        if any(value is not None for value in training_fields) and not all(
            value is not None for value in training_fields
        ):
            raise ValidationError(
                'La referencia, huella y cantidad del conjunto de entrenamiento deben registrarse juntas.'
            )
        if self.conjunto_entrenamiento_sha256 is not None and not re.fullmatch(
            r'[0-9a-f]{64}', self.conjunto_entrenamiento_sha256
        ):
            raise ValidationError(
                {'conjunto_entrenamiento_sha256': 'Se requiere un SHA-256 hexadecimal válido.'}
            )
        for field in ('conjunto_calibracion_sha256', 'conjunto_prueba_sha256'):
            digest = getattr(self, field)
            if digest is not None and not re.fullmatch(r'[0-9a-f]{64}', digest):
                raise ValidationError({field: 'Se requiere un SHA-256 hexadecimal válido.'})

    @property
    def actividades_entrenamiento_distintas(self):
        if self.cantidad_actividades_entrenamiento is not None:
            return self.cantidad_actividades_entrenamiento
        if not (self.conjunto_entrenamiento_uri or '').startswith('snapshot_ids:'):
            return 0
        snapshot_ids = self.conjunto_entrenamiento_uri.removeprefix('snapshot_ids:').split(',')
        return SnapshotCaracteristicas.objects.filter(
            pk__in=snapshot_ids,
        ).values('actividad_id').distinct().count()

    @property
    def estado_operativo(self):
        suficiente = (
            self.actividades_entrenamiento_distintas
            >= settings.CANTRA_ML_MIN_TRAINING_ACTIVITIES
            and (self.cantidad_patrones_entrenamiento_distintos or 0)
            >= settings.CANTRA_ML_MIN_DISTINCT_TRAINING_PATTERNS
            and (self.cantidad_calibracion or 0)
            >= settings.CANTRA_ML_MIN_CALIBRATION_ACTIVITIES
            and (self.cantidad_prueba or 0)
            >= settings.CANTRA_ML_MIN_TEST_ACTIVITIES
            and self.umbral is not None
            and bool(self.metodo_calibracion)
        )
        if not suficiente:
            return 'insuficiente'
        if self.estado_ciclo:
            return self.estado_ciclo
        return self.Estado.ACTIVO if self.activo else self.Estado.INACTIVO

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.get(pk=self.pk)
            immutable_fields = (
                'version',
                'algoritmo',
                'metodo_puntuacion',
                'version_esquema',
                'parametros',
                'preprocesamiento',
                'umbral',
                'metodo_calibracion',
                'tasa_objetivo_alertas',
                'entrenado_en',
                'artefacto_uri',
                'artefacto_sha256',
                'conjunto_entrenamiento_uri',
                'conjunto_entrenamiento_sha256',
                'cantidad_entrenamiento',
                'cantidad_actividades_entrenamiento',
                'cantidad_patrones_entrenamiento_distintos',
                'conjunto_calibracion_uri',
                'conjunto_calibracion_sha256',
                'cantidad_calibracion',
                'conjunto_prueba_uri',
                'conjunto_prueba_sha256',
                'cantidad_prueba',
                'version_predecesora_id',
            )
            if any(getattr(old, field) != getattr(self, field) for field in immutable_fields):
                raise ValidationError('Las versiones de modelo y su umbral son inmutables.')
        self.full_clean()
        return super().save(*args, **kwargs)


class PuntuacionAnomalia(models.Model):
    snapshot = models.ForeignKey(
        SnapshotCaracteristicas,
        on_delete=models.PROTECT,
        related_name='puntuaciones',
    )
    modelo = models.ForeignKey(
        ModeloAnomalia,
        on_delete=models.PROTECT,
        related_name='puntuaciones',
    )
    puntuacion = models.FloatField()
    calculada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'puntuacion_anomalia'
        ordering = ['-calculada_en', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['snapshot', 'modelo'],
                name='puntuacion_snapshot_modelo_unica',
            ),
        ]
        indexes = [models.Index(fields=['-calculada_en'], name='puntuacion_fecha_idx')]

    def clean(self):
        super().clean()
        if self.puntuacion is not None and not math.isfinite(self.puntuacion):
            raise ValidationError({'puntuacion': 'La puntuación debe ser un valor finito.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def clasificacion(self):
        if self.puntuacion < self.modelo.umbral:
            return 'posible_anomalia'
        return 'habitual'

    def delete(self, *args, **kwargs):
        raise ValidationError('Las puntuaciones de anomalía se conservan como historial.')


class RevisionAnomalia(models.Model):
    class Decision(models.TextChoices):
        CONFIRMADA = 'confirmada', 'Confirmada'
        DESCARTADA = 'descartada', 'Descartada'

    puntuacion = models.OneToOneField(
        PuntuacionAnomalia,
        on_delete=models.PROTECT,
        related_name='revision',
    )
    decision = models.CharField(max_length=12, choices=Decision.choices)
    comentario = models.TextField()
    revisada_en = models.DateTimeField(auto_now_add=True)
    revisada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='revisiones_anomalia',
    )

    class Meta:
        db_table = 'revision_anomalia'
        ordering = ['-revisada_en', '-id']
        constraints = [
            models.CheckConstraint(
                condition=Q(decision__in=['confirmada', 'descartada']),
                name='revision_decision_valida',
            ),
        ]

    def clean(self):
        super().clean()
        if not self.comentario.strip():
            raise ValidationError({'comentario': 'El comentario no puede estar vacío.'})

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('La decisión de revisión no se modifica.')
        self.full_clean()
        return super().save(*args, **kwargs)


class EvaluacionModelo(models.Model):
    modelo = models.ForeignKey(
        ModeloAnomalia,
        on_delete=models.PROTECT,
        related_name='evaluaciones',
    )
    ejecutada_en = models.DateTimeField(auto_now_add=True)
    conjunto_prueba_uri = models.TextField()
    conjunto_prueba_sha256 = models.CharField(max_length=64)
    cantidad_registros = models.PositiveIntegerField()
    cantidad_etiquetados = models.PositiveIntegerField()
    precision_score = models.DecimalField(max_digits=6, decimal_places=5, null=True, blank=True)
    recall = models.DecimalField(max_digits=6, decimal_places=5, null=True, blank=True)
    f1_score = models.DecimalField(max_digits=6, decimal_places=5, null=True, blank=True)
    balanced_accuracy = models.DecimalField(max_digits=6, decimal_places=5, null=True, blank=True)
    roc_auc = models.DecimalField(max_digits=6, decimal_places=5, null=True, blank=True)
    metricas_confiables = models.BooleanField(null=True, blank=True)
    motivo_confiabilidad = models.TextField(null=True, blank=True)
    true_positive = models.PositiveIntegerField(null=True, blank=True)
    false_positive = models.PositiveIntegerField(null=True, blank=True)
    true_negative = models.PositiveIntegerField(null=True, blank=True)
    false_negative = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = 'evaluacion_modelo'
        ordering = ['-ejecutada_en', '-id']
        constraints = [
            models.CheckConstraint(
                condition=Q(cantidad_etiquetados__lte=F('cantidad_registros')),
                name='evaluacion_etiquetados_validos',
            ),
            models.CheckConstraint(
                condition=(
                    Q(precision_score__isnull=True)
                    | Q(precision_score__gte=0, precision_score__lte=1)
                ),
                name='evaluacion_precision_rango',
            ),
            models.CheckConstraint(
                condition=Q(recall__isnull=True) | Q(recall__gte=0, recall__lte=1),
                name='evaluacion_recall_rango',
            ),
            models.CheckConstraint(
                condition=Q(f1_score__isnull=True) | Q(f1_score__gte=0, f1_score__lte=1),
                name='evaluacion_f1_rango',
            ),
        ]

    def clean(self):
        super().clean()
        if not re.fullmatch(r'[0-9a-f]{64}', self.conjunto_prueba_sha256 or ''):
            raise ValidationError({'conjunto_prueba_sha256': 'Se requiere un SHA-256 hexadecimal válido.'})

    def delete(self, *args, **kwargs):
        raise ValidationError('Las evaluaciones del modelo se conservan como historial.')
