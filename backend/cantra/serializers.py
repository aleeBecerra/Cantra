from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from .models import (
    ActividadAlimentacion,
    Canino,
    Estancia,
    HorarioEstancia,
    HorarioPlan,
    ModeloAnomalia,
    PlanAlimentacion,
    PuntuacionAnomalia,
    RestriccionCanina,
    RevisionAnomalia,
    VersionPlan,
    VersionHorarioEstancia,
)


User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'email', 'is_active', 'role']

    def get_role(self, user):
        if user.is_superuser:
            return 'Administrador'
        return user.groups.filter(name__in=['Administrador', 'Personal']).values_list(
            'name', flat=True
        ).first()


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=['Administrador', 'Personal'])

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError('Ese nombre de usuario ya está registrado.')
        return value

    def validate_password(self, value):
        user = User(
            username=self.initial_data.get('username', ''),
            first_name=self.initial_data.get('first_name', ''),
            last_name=self.initial_data.get('last_name', ''),
            email=self.initial_data.get('email', ''),
        )
        try:
            validate_password(value, user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value

    def create(self, validated_data):
        role = validated_data.pop('role')
        user = User.objects.create_user(**validated_data)
        group = Group.objects.get(name=role)
        user.groups.set([group])
        return user


class RestriccionCaninaSerializer(serializers.ModelSerializer):
    class Meta:
        model = RestriccionCanina
        fields = [
            'id', 'canino', 'tipo', 'descripcion', 'creado_en', 'activa',
            'desactivada_en', 'desactivada_por',
        ]
        read_only_fields = ['creado_en', 'activa', 'desactivada_en', 'desactivada_por']

    def validate_descripcion(self, value):
        if not value.strip():
            raise serializers.ValidationError('La descripción no puede estar vacía.')
        return value.strip()

    def validate_canino(self, value):
        if not value.activo:
            raise serializers.ValidationError('No se puede asociar una restricción a un canino inactivo.')
        return value


class CaninoSerializer(serializers.ModelSerializer):
    restricciones = RestriccionCaninaSerializer(many=True, read_only=True)

    class Meta:
        model = Canino
        fields = [
            'id', 'codigo_identificacion', 'nombre', 'peso_kg', 'activo', 'creado_en',
            'actualizado_en', 'dado_de_baja_en', 'dado_de_baja_por', 'restricciones',
        ]
        read_only_fields = [
            'activo', 'creado_en', 'actualizado_en', 'dado_de_baja_en', 'dado_de_baja_por',
        ]


class RestrictionCreateInputSerializer(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=RestriccionCanina.Tipo.choices)
    descripcion = serializers.CharField()

    def validate_descripcion(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('La descripción no puede estar vacía.')
        return value


class CaninoCreateSerializer(CaninoSerializer):
    restricciones_nuevas = RestrictionCreateInputSerializer(
        many=True,
        required=False,
        write_only=True,
    )

    class Meta(CaninoSerializer.Meta):
        fields = CaninoSerializer.Meta.fields + ['restricciones_nuevas']

    @transaction.atomic
    def create(self, validated_data):
        restrictions = validated_data.pop('restricciones_nuevas', [])
        canine = super().create(validated_data)
        RestriccionCanina.objects.bulk_create([
            RestriccionCanina(canino=canine, **restriction)
            for restriction in restrictions
        ])
        return canine


class HorarioInputSerializer(serializers.Serializer):
    dia_semana_iso = serializers.IntegerField(min_value=1, max_value=7)
    hora_local = serializers.TimeField()


class PlanVersionInputSerializer(serializers.Serializer):
    tipo_alimento = serializers.CharField()
    cantidad = serializers.DecimalField(
        max_digits=10,
        decimal_places=3,
        min_value=Decimal('0.001'),
    )
    unidad = serializers.CharField(max_length=30)
    indicaciones = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    indicaciones_desde = serializers.DateField(required=False, allow_null=True)
    indicaciones_hasta = serializers.DateField(required=False, allow_null=True)
    horarios = HorarioInputSerializer(many=True, allow_empty=False)

    def validate(self, attrs):
        for field in ('tipo_alimento', 'unidad'):
            attrs[field] = attrs[field].strip()
            if not attrs[field]:
                raise serializers.ValidationError({field: 'Este campo no puede estar vacío.'})
        keys = [
            (item['dia_semana_iso'], item['hora_local'])
            for item in attrs['horarios']
        ]
        if len(keys) != len(set(keys)):
            raise serializers.ValidationError({'horarios': 'Hay horarios duplicados.'})
        if attrs.get('indicaciones_hasta') and (
            not attrs.get('indicaciones_desde')
            or attrs['indicaciones_hasta'] <= attrs['indicaciones_desde']
        ):
            raise serializers.ValidationError(
                {'indicaciones_hasta': 'Debe ser posterior al inicio de las indicaciones.'}
            )
        return attrs


class HorarioPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = HorarioPlan
        fields = ['id', 'dia_semana_iso', 'hora_local']


class VersionPlanSerializer(serializers.ModelSerializer):
    horarios = HorarioPlanSerializer(many=True, read_only=True)

    class Meta:
        model = VersionPlan
        fields = [
            'id', 'numero_version', 'tipo_alimento', 'cantidad', 'unidad', 'indicaciones',
            'indicaciones_desde', 'indicaciones_hasta', 'vigente_desde', 'vigente_hasta',
            'creada_en', 'creada_por', 'cerrada_en', 'cerrada_por', 'horarios',
        ]


class PlanSerializer(serializers.ModelSerializer):
    canino_nombre = serializers.CharField(source='canino.nombre', read_only=True)
    versiones = VersionPlanSerializer(many=True, read_only=True)

    class Meta:
        model = PlanAlimentacion
        fields = ['id', 'canino', 'canino_nombre', 'creado_en', 'activo', 'versiones']
        read_only_fields = ['creado_en', 'activo']


class DayScheduleExceptionInputSerializer(serializers.Serializer):
    fecha = serializers.DateField()
    horarios = serializers.ListField(
        child=serializers.TimeField(),
        allow_empty=True,
    )

    def validate_horarios(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError('No se permiten horas duplicadas en un día.')
        return value


class StayScheduleInputMixin(serializers.Serializer):
    fecha_ingreso = serializers.DateField()
    fecha_salida = serializers.DateField()
    horario_general = serializers.ListField(
        child=serializers.TimeField(),
        allow_empty=False,
    )
    excepciones = DayScheduleExceptionInputSerializer(many=True, required=False)

    def validate_horario_general(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError('No se permiten horas generales duplicadas.')
        return value

    def validate(self, attrs):
        if attrs['fecha_salida'] < attrs['fecha_ingreso']:
            raise serializers.ValidationError({
                'fecha_salida': 'La salida no puede ser anterior al ingreso.',
            })
        exceptions = attrs.get('excepciones', [])
        dates = [item['fecha'] for item in exceptions]
        if len(dates) != len(set(dates)):
            raise serializers.ValidationError({
                'excepciones': 'Solo puede configurarse una excepción por fecha.',
            })
        if any(not attrs['fecha_ingreso'] <= day <= attrs['fecha_salida'] for day in dates):
            raise serializers.ValidationError({
                'excepciones': 'Cada excepción debe quedar dentro de la estancia.',
            })
        return attrs


class StayCreateSerializer(StayScheduleInputMixin):
    canino = serializers.PrimaryKeyRelatedField(
        queryset=Canino.objects.filter(activo=True),
    )


class PlanAndStayInputSerializer(PlanVersionInputSerializer):
    canino = serializers.PrimaryKeyRelatedField(
        queryset=Canino.objects.filter(activo=True),
    )
    estancia = StayScheduleInputMixin()


class StayScheduleUpdateSerializer(StayScheduleInputMixin):
    pass


class StayScheduleVersionSerializer(serializers.ModelSerializer):
    horario_general = serializers.SerializerMethodField()
    excepciones = serializers.SerializerMethodField()

    class Meta:
        model = VersionHorarioEstancia
        fields = [
            'id', 'numero_version', 'vigente_desde', 'vigente_hasta',
            'horario_general', 'excepciones',
        ]

    def get_horario_general(self, version):
        return list(
            version.horarios.filter(fecha__isnull=True)
            .order_by('hora_local')
            .values_list('hora_local', flat=True)
        )

    def get_excepciones(self, version):
        dates = version.horarios.filter(fecha__isnull=False).values_list(
            'fecha', flat=True
        ).distinct()
        return [
            {
                'fecha': day,
                'horarios': list(
                    version.horarios.filter(fecha=day, hora_local__isnull=False)
                    .order_by('hora_local')
                    .values_list('hora_local', flat=True)
                ),
            }
            for day in dates
        ]


class EstanciaSerializer(serializers.ModelSerializer):
    canino_nombre = serializers.CharField(source='canino.nombre', read_only=True)
    versiones_horario = StayScheduleVersionSerializer(many=True, read_only=True)

    class Meta:
        model = Estancia
        fields = [
            'id', 'canino', 'canino_nombre', 'fecha_ingreso', 'fecha_salida',
            'creada_en', 'creada_por', 'versiones_horario',
        ]
        read_only_fields = fields


class ActivitySerializer(serializers.ModelSerializer):
    canino_id = serializers.IntegerField(source='canino.id', read_only=True)
    canino_nombre = serializers.CharField(source='canino.nombre', read_only=True)
    version_plan = serializers.IntegerField(source='version_plan.numero_version', read_only=True)
    dia_semana_iso = serializers.IntegerField(read_only=True)
    hora_local = serializers.TimeField(read_only=True)
    responsable_nombre = serializers.CharField(source='responsable.username', read_only=True)
    cancelada_por_nombre = serializers.CharField(source='cancelada_por.username', read_only=True)
    categoria_panel = serializers.CharField(read_only=True)
    alerta_operativa_retraso = serializers.BooleanField(read_only=True)
    minutos_retraso_operativo = serializers.FloatField(read_only=True)
    limite_retraso_operativo_minutos = serializers.SerializerMethodField()

    def get_limite_retraso_operativo_minutos(self, activity):
        from django.conf import settings

        return settings.CANTRA_OPERATIONAL_DELAY_MINUTES

    class Meta:
        model = ActividadAlimentacion
        fields = [
            'id', 'horario_plan', 'estancia', 'version_horario', 'version_plan_snapshot',
            'canino_id', 'canino_nombre', 'version_plan',
            'dia_semana_iso', 'hora_local', 'programada_para', 'estado', 'categoria_panel',
            'alerta_operativa_retraso', 'minutos_retraso_operativo',
            'limite_retraso_operativo_minutos',
            'ejecutada_en', 'responsable', 'responsable_nombre', 'observaciones',
            'motivo_retraso', 'cancelada_en', 'cancelada_por', 'cancelada_por_nombre',
            'generada_en',
        ]
        read_only_fields = fields


class ExecutionSerializer(serializers.Serializer):
    observaciones = serializers.CharField(required=False, allow_blank=True)
    motivo_retraso = serializers.CharField(required=False, allow_blank=True)


class ActivityCorrectionSerializer(serializers.Serializer):
    programada_para = serializers.DateTimeField(required=False)
    estado = serializers.ChoiceField(
        choices=[
            choice for choice in ActividadAlimentacion.Estado.choices
            if choice[0] != ActividadAlimentacion.Estado.CANCELADA
        ],
        required=False,
    )
    ejecutada_en = serializers.DateTimeField(required=False, allow_null=True)
    responsable = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )
    observaciones = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    motivo_retraso = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('Debe enviar al menos un campo para corregir.')
        return attrs


class AnomalyScoreSerializer(serializers.ModelSerializer):
    clasificacion = serializers.CharField(read_only=True)
    actividad_id = serializers.IntegerField(source='snapshot.actividad_id', read_only=True)
    canino_nombre = serializers.CharField(source='snapshot.actividad.canino.nombre', read_only=True)
    actividad_programada = serializers.DateTimeField(
        source='snapshot.actividad.programada_para',
        read_only=True,
    )
    actividad_estado = serializers.CharField(
        source='snapshot.actividad.estado',
        read_only=True,
    )
    modelo_version = serializers.CharField(source='modelo.version', read_only=True)
    modelo_estado = serializers.CharField(source='modelo.estado_operativo', read_only=True)
    umbral = serializers.FloatField(source='modelo.umbral', read_only=True, allow_null=True)
    revision = serializers.SerializerMethodField()

    class Meta:
        model = PuntuacionAnomalia
        fields = [
            'id', 'snapshot', 'actividad_id', 'canino_nombre', 'actividad_programada',
            'actividad_estado', 'modelo', 'modelo_version', 'puntuacion', 'clasificacion',
            'modelo_estado', 'umbral', 'calculada_en', 'revision',
        ]

    def get_revision(self, score):
        try:
            revision = score.revision
        except RevisionAnomalia.DoesNotExist:
            return None
        return {
            'decision': revision.decision,
            'comentario': revision.comentario,
            'revisada_en': revision.revisada_en,
            'revisada_por': revision.revisada_por_id,
        }


class AnomalyReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=RevisionAnomalia.Decision.choices)
    comentario = serializers.CharField()

    def validate_comentario(self, value):
        if not value.strip():
            raise serializers.ValidationError('El comentario es obligatorio.')
        return value.strip()


class ModelSerializer(serializers.ModelSerializer):
    estado = serializers.CharField(source='estado_operativo', read_only=True)
    actividades_entrenamiento_distintas = serializers.IntegerField(read_only=True)
    evaluacion_confiable = serializers.SerializerMethodField()

    def get_evaluacion_confiable(self, model):
        return model.evaluaciones.filter(metricas_confiables=True).exists()

    class Meta:
        model = ModeloAnomalia
        fields = [
            'id', 'version', 'algoritmo', 'metodo_puntuacion', 'version_esquema',
            'parametros', 'preprocesamiento', 'umbral', 'metodo_calibracion',
            'tasa_objetivo_alertas', 'entrenado_en', 'artefacto_uri',
            'artefacto_sha256', 'conjunto_entrenamiento_uri',
            'conjunto_entrenamiento_sha256', 'cantidad_entrenamiento',
            'cantidad_actividades_entrenamiento', 'actividades_entrenamiento_distintas',
            'cantidad_patrones_entrenamiento_distintos',
            'conjunto_calibracion_uri', 'conjunto_calibracion_sha256',
            'cantidad_calibracion', 'conjunto_prueba_uri', 'conjunto_prueba_sha256',
            'cantidad_prueba', 'estado_ciclo', 'estado', 'evaluacion_confiable',
            'version_predecesora',
            'activado_en', 'activado_por', 'activo',
        ]
        read_only_fields = fields


def raise_drf_validation_error(exc):
    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
        raise serializers.ValidationError(detail) from exc
    raise exc
