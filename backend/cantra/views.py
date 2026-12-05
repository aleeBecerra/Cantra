from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.utils.decorators import method_decorator
from openpyxl import Workbook
from rest_framework import status, viewsets
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    ActividadAlimentacion,
    Canino,
    Estancia,
    ModeloAnomalia,
    PlanAlimentacion,
    PuntuacionAnomalia,
    RestriccionCanina,
    RevisionAnomalia,
    SnapshotCaracteristicas,
)
from .permissions import AdminOnly, AuthenticatedReadOnly, CantraAuthenticated
from .serializers import (
    ActivityCorrectionSerializer,
    ActivitySerializer,
    AnomalyReviewSerializer,
    AnomalyScoreSerializer,
    CaninoCreateSerializer,
    CaninoSerializer,
    EstanciaSerializer,
    ExecutionSerializer,
    ModelSerializer,
    PlanSerializer,
    PlanAndStayInputSerializer,
    PlanVersionInputSerializer,
    RestriccionCaninaSerializer,
    StayCreateSerializer,
    StayScheduleUpdateSerializer,
    UserCreateSerializer,
    UserSerializer,
)
from .services import (
    ADMIN_GROUP,
    activate_anomaly_model,
    correct_activity,
    create_plan,
    create_plan_with_stay,
    create_stay,
    deactivate_canine,
    deactivate_plan,
    deactivate_restriction,
    ensure_default_groups,
    evaluate_anomaly_model,
    generate_activities,
    record_execution,
    revise_plan,
    revise_stay_schedule,
    review_anomaly,
    train_anomaly_model,
    user_has_role,
)
from .synthetic_model import predict_synthetic_snapshots, predict_synthetic_test_set


User = get_user_model()


class SyntheticDemoUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = 'La demostración sintética de Isolation Forest no está disponible.'
    default_code = 'synthetic_demo_unavailable'


def _admin(user):
    return user.is_superuser or user_has_role(user, ADMIN_GROUP)


def _exclude_inactive_pending_activities(activities):
    inactive_schedule = (
        Q(horario_plan__version_plan__plan__activo=False)
        | Q(horario_plan__version_plan__plan__canino__activo=False)
        | Q(version_plan_snapshot__plan__activo=False)
        | Q(version_plan_snapshot__plan__canino__activo=False)
        | Q(estancia__canino__activo=False)
    )
    return activities.exclude(
        Q(estado=ActividadAlimentacion.Estado.PENDIENTE) & inactive_schedule
    )


def _raise_validation(exc):
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, 'message_dict'):
            raise ValidationError(exc.message_dict) from exc
        raise ValidationError(exc.messages) from exc
    raise exc


def _excel_safe(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return f"'{value}"
    return value


@method_decorator(ensure_csrf_cookie, name='dispatch')
class CsrfView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({'detail': 'CSRF cookie set.'})


@method_decorator(csrf_protect, name='dispatch')
class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get('username', '')
        password = request.data.get('password', '')
        if not isinstance(username, str) or not isinstance(password, str):
            return Response(
                {'detail': 'Usuario o contraseña incorrectos.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = authenticate(request, username=username, password=password)
        if user is None:
            try:
                inactive_user = User._default_manager.get_by_natural_key(username)
            except User.DoesNotExist:
                inactive_user = None
            if (
                inactive_user
                and not inactive_user.is_active
                and inactive_user.check_password(password)
            ):
                return Response(
                    {'detail': 'La cuenta está desactivada. Contacta al administrador.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return Response(
                {'detail': 'Usuario o contraseña incorrectos.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not user.is_superuser and not user.groups.filter(
            name__in=['Administrador', 'Personal']
        ).exists():
            return Response({'detail': 'La cuenta no tiene un rol habilitado.'}, status=403)
        login(request, user)
        return Response({'user': UserSerializer(user).data})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CurrentUserView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        if (
            not request.user.is_authenticated
            or not request.user.is_active
            or not (
                request.user.is_superuser
                or request.user.groups.filter(name__in=['Administrador', 'Personal']).exists()
            )
        ):
            return Response({'authenticated': False, 'user': None})
        return Response({'authenticated': True, 'user': UserSerializer(request.user).data})


class UserManagementView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request):
        return Response(UserSerializer(User.objects.order_by('username'), many=True).data)

    def post(self, request):
        ensure_default_groups()
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                user = serializer.save()
        except IntegrityError as exc:
            raise ValidationError({'username': 'Ese nombre de usuario ya está registrado.'}) from exc
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def patch(self, request, user_id):
        user = User.objects.get(pk=user_id)
        value = request.data.get('is_active')
        if not isinstance(value, bool):
            raise ValidationError({'is_active': 'Debe ser un valor booleano.'})
        if user.is_superuser or user.pk == request.user.pk:
            return Response({'detail': 'No se puede cambiar el estado de esta cuenta desde aquí.'}, status=400)
        if user.is_active and not value and user.groups.filter(name=ADMIN_GROUP).exists():
            active_admins = User.objects.filter(
                is_active=True,
                groups__name=ADMIN_GROUP,
            ).distinct().count()
            if active_admins <= 1:
                return Response({'detail': 'Debe quedar al menos un administrador activo.'}, status=400)
        user.is_active = value
        user.save(update_fields=['is_active'])
        return Response(UserSerializer(user).data)


class ResponsibleListView(APIView):
    permission_classes = [CantraAuthenticated]

    def get(self, request):
        users = User.objects.filter(
            is_active=True,
            groups__name__in=['Administrador', 'Personal'],
        ).distinct().order_by('username')
        return Response([
            {'id': user.id, 'username': user.username}
            for user in users
        ])


class CaninoViewSet(viewsets.ModelViewSet):
    serializer_class = CaninoSerializer
    queryset = Canino.objects.prefetch_related('restricciones').select_related('dado_de_baja_por')
    permission_classes = [AuthenticatedReadOnly]
    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']

    def get_permissions(self):
        if self.action in {'list', 'retrieve'}:
            return [CantraAuthenticated()]
        if self.action in {'create', 'update', 'partial_update'}:
            return [CantraAuthenticated()]
        return [AdminOnly()]

    def get_serializer_class(self):
        if self.action == 'create':
            return CaninoCreateSerializer
        return super().get_serializer_class()

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.query_params.get('incluir_inactivos') != 'true':
            queryset = queryset.filter(activo=True)
        name = self.request.query_params.get('nombre')
        if name:
            queryset = queryset.filter(nombre__icontains=name)
        return queryset

    def perform_create(self, serializer):
        serializer.save()

    def perform_update(self, serializer):
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        return Response(
            {'detail': 'No se eliminan caninos; utilice la baja lógica.'},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def partial_update(self, request, *args, **kwargs):
        if 'activo' in request.data or 'dado_de_baja_en' in request.data:
            return Response({'detail': 'Use la operación de baja lógica.'}, status=400)
        return super().partial_update(request, *args, **kwargs)


class CaninoDeactivateView(APIView):
    permission_classes = [AdminOnly]

    def post(self, request, canino_id):
        canino = Canino.objects.get(pk=canino_id)
        if not canino.activo:
            return Response({'detail': 'El canino ya está dado de baja.'}, status=400)
        deactivate_canine(canino, request.user)
        return Response(CaninoSerializer(canino).data)


class RestriccionViewSet(viewsets.ModelViewSet):
    serializer_class = RestriccionCaninaSerializer
    queryset = RestriccionCanina.objects.select_related('canino', 'desactivada_por')
    permission_classes = [AuthenticatedReadOnly]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_permissions(self):
        return [CantraAuthenticated()]

    def get_queryset(self):
        queryset = super().get_queryset()
        canine = self.request.query_params.get('canino')
        if canine:
            queryset = queryset.filter(canino_id=canine)
        if self.request.query_params.get('incluir_inactivas') != 'true':
            queryset = queryset.filter(activa=True)
        return queryset


class RestriccionDeactivateView(APIView):
    permission_classes = [AdminOnly]

    def post(self, request, restriction_id):
        restriction = RestriccionCanina.objects.get(pk=restriction_id)
        if not restriction.activa:
            return Response({'detail': 'La restricción ya está desactivada.'}, status=400)
        deactivate_restriction(restriction, request.user)
        return Response(RestriccionCaninaSerializer(restriction).data)


class PlanListCreateView(APIView):
    permission_classes = [CantraAuthenticated]

    def get(self, request):
        plans = PlanAlimentacion.objects.select_related('canino').prefetch_related(
            'versiones__horarios'
        )
        canine = request.query_params.get('canino')
        if canine:
            plans = plans.filter(canino_id=canine)
        return Response(PlanSerializer(plans, many=True).data)

    def post(self, request):
        serializer = PlanVersionInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        canino = Canino.objects.get(pk=request.data.get('canino'), activo=True)
        if PlanAlimentacion.objects.filter(canino=canino).exists():
            return Response({'detail': 'El canino ya tiene un plan.'}, status=400)
        values = serializer.validated_data.copy()
        schedules = values.pop('horarios')
        try:
            plan = create_plan(canino, values, schedules, request.user)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(PlanSerializer(plan).data, status=status.HTTP_201_CREATED)


class PlanDetailView(APIView):
    permission_classes = [AuthenticatedReadOnly]

    def get(self, request, plan_id):
        plan = PlanAlimentacion.objects.select_related('canino').prefetch_related(
            'versiones__horarios'
        ).get(pk=plan_id)
        return Response(PlanSerializer(plan).data)

    def put(self, request, plan_id):
        if not _admin(request.user):
            return Response({'detail': 'Se requiere rol Administrador.'}, status=403)
        plan = PlanAlimentacion.objects.get(pk=plan_id)
        serializer = PlanVersionInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data.copy()
        schedules = values.pop('horarios')
        try:
            revise_plan(plan, values, schedules, request.user)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(PlanSerializer(plan).data)

    def delete(self, request, plan_id):
        if not _admin(request.user):
            return Response({'detail': 'Se requiere rol Administrador.'}, status=403)
        plan = PlanAlimentacion.objects.get(pk=plan_id)
        try:
            deactivate_plan(plan, request.user)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PlanAndStayCreateView(APIView):
    permission_classes = [CantraAuthenticated]

    def post(self, request):
        serializer = PlanAndStayInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data.copy()
        canino = values.pop('canino')
        schedules = values.pop('horarios')
        stay_data = values.pop('estancia')
        try:
            plan, stay = create_plan_with_stay(
                canino,
                values,
                schedules,
                stay_data,
                request.user,
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {'estancia': 'No se pudo guardar; revise que el período no se solape.'}
            ) from exc
        return Response(
            {
                'plan': PlanSerializer(plan).data,
                'estancia': EstanciaSerializer(stay).data,
            },
            status=status.HTTP_201_CREATED,
        )


class EstanciaListCreateView(APIView):
    permission_classes = [CantraAuthenticated]

    def get(self, request):
        stays = Estancia.objects.select_related('canino', 'creada_por').prefetch_related(
            'versiones_horario__horarios'
        )
        if request.query_params.get('canino'):
            stays = stays.filter(canino_id=request.query_params['canino'])
        return Response(EstanciaSerializer(stays, many=True).data)

    def post(self, request):
        serializer = StayCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        try:
            stay = create_stay(
                values['canino'],
                values['fecha_ingreso'],
                values['fecha_salida'],
                values['horario_general'],
                values.get('excepciones', []),
                request.user,
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {'fecha_ingreso': 'El período se solapa con otra estancia del canino.'}
            ) from exc
        return Response(
            EstanciaSerializer(stay).data,
            status=status.HTTP_201_CREATED,
        )


class EstanciaDetailView(APIView):
    permission_classes = [AuthenticatedReadOnly]

    def get(self, request, estancia_id):
        stay = Estancia.objects.select_related('canino', 'creada_por').prefetch_related(
            'versiones_horario__horarios'
        ).get(pk=estancia_id)
        return Response(EstanciaSerializer(stay).data)

    def put(self, request, estancia_id):
        if not _admin(request.user):
            return Response({'detail': 'Se requiere rol Administrador.'}, status=403)
        stay = Estancia.objects.get(pk=estancia_id)
        serializer = StayScheduleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if (
            values['fecha_ingreso'] != stay.fecha_ingreso
            or values['fecha_salida'] != stay.fecha_salida
        ):
            raise ValidationError(
                'Las fechas de una estancia registrada no se editan; registre otra estancia.'
            )
        try:
            revise_stay_schedule(
                stay,
                values['horario_general'],
                values.get('excepciones', []),
                request.user,
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        except IntegrityError as exc:
            raise ValidationError('No se pudo guardar una versión de horario sin solapamientos.') from exc
        stay.refresh_from_db()
        return Response(EstanciaSerializer(stay).data)


class ActivityListView(APIView):
    permission_classes = [CantraAuthenticated]

    def get(self, request):
        target_date = request.query_params.get('fecha')
        start_value = request.query_params.get('desde')
        end_value = request.query_params.get('hasta')
        if target_date and (start_value or end_value):
            raise ValidationError('Use fecha o el intervalo desde/hasta, no ambos.')
        if bool(start_value) != bool(end_value):
            raise ValidationError({'detail': 'Indique desde y hasta para consultar un período.'})
        if start_value and end_value:
            try:
                start_day = date.fromisoformat(start_value)
                end_day = date.fromisoformat(end_value)
            except ValueError as exc:
                raise ValidationError({'detail': 'Use fechas válidas en formato AAAA-MM-DD.'}) from exc
            if end_day < start_day:
                raise ValidationError({'hasta': 'Debe ser igual o posterior a desde.'})
            if (end_day - start_day).days > 6:
                raise ValidationError({'hasta': 'El calendario admite un máximo de siete días.'})
            day = start_day
            while day <= end_day:
                generate_activities(day)
                day += timedelta(days=1)
            start = timezone.make_aware(datetime.combine(start_day, time.min))
            end = timezone.make_aware(datetime.combine(end_day + timedelta(days=1), time.min))
            activities = ActividadAlimentacion.objects.filter(
                programada_para__gte=start,
                programada_para__lt=end,
            )
        elif target_date:
            try:
                day = date.fromisoformat(target_date)
            except ValueError as exc:
                raise ValidationError({'fecha': 'Use el formato AAAA-MM-DD.'}) from exc
            generate_activities(day)
            start = timezone.make_aware(datetime.combine(day, time.min))
            end = start + timedelta(days=1)
            activities = ActividadAlimentacion.objects.filter(
                programada_para__gte=start, programada_para__lt=end
            )
        else:
            activities = ActividadAlimentacion.objects.all()
        if request.query_params.get('incluir_inactivos') != 'true':
            activities = _exclude_inactive_pending_activities(activities)
        if request.query_params.get('canino'):
            activities = activities.filter(
                Q(horario_plan__version_plan__plan__canino_id=request.query_params['canino'])
                | Q(estancia__canino_id=request.query_params['canino'])
            )
        if request.query_params.get('estado'):
            activities = activities.filter(estado=request.query_params['estado'])
        if request.query_params.get('responsable'):
            activities = activities.filter(responsable_id=request.query_params['responsable'])
        return Response(ActivitySerializer(activities.select_related(
            'responsable',
            'horario_plan__version_plan__plan__canino',
            'version_plan_snapshot__plan__canino',
            'estancia__canino',
            'cancelada_por',
        ), many=True).data)


class ActivityExecutionView(APIView):
    permission_classes = [CantraAuthenticated]

    def post(self, request, activity_id):
        serializer = ExecutionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        activity = ActividadAlimentacion.objects.get(pk=activity_id)
        try:
            result = record_execution(
                activity,
                request.user,
                serializer.validated_data.get('observaciones', ''),
                serializer.validated_data.get('motivo_retraso', ''),
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(ActivitySerializer(result).data)


class ActivityCorrectionView(APIView):
    permission_classes = [AdminOnly]

    def patch(self, request, activity_id):
        serializer = ActivityCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        activity = ActividadAlimentacion.objects.get(pk=activity_id)
        try:
            result = correct_activity(activity, serializer.validated_data, request.user)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(ActivitySerializer(result).data)


class DashboardView(APIView):
    permission_classes = [CantraAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        generate_activities(today)
        activities = list(
            _exclude_inactive_pending_activities(
                ActividadAlimentacion.objects.filter(
                    programada_para__date=today,
                ).exclude(
                    estado=ActividadAlimentacion.Estado.CANCELADA,
                ).select_related(
                    'responsable',
                    'horario_plan__version_plan__plan__canino',
                    'version_plan_snapshot__plan__canino',
                    'estancia__canino',
                )
            )
        )
        categories = {'pendiente': [], 'realizada': [], 'retrasada': []}
        for activity in activities:
            categories[activity.categoria_panel].append(activity)
        active_model = ModeloAnomalia.objects.filter(activo=True).first()
        anomaly_count = 0
        if (
            _admin(request.user)
            and active_model
            and active_model.estado_operativo == ModeloAnomalia.Estado.ACTIVO
        ):
            anomaly_count = PuntuacionAnomalia.objects.filter(
                modelo=active_model,
                puntuacion__lt=F('modelo__umbral'),
                revision__isnull=True,
            ).count()
        return Response({
            'fecha': today,
            'caninos_total': Canino.objects.count(),
            'conteos': {
                **{name: len(items) for name, items in categories.items()},
                'programadas': len(activities),
            },
            'anomalias_pendientes': anomaly_count if _admin(request.user) else None,
            'alertas_operativas': sum(
                activity.alerta_operativa_retraso for activity in activities
            ),
            'limite_retraso_operativo_minutos': settings.CANTRA_OPERATIONAL_DELAY_MINUTES,
            'actividades': ActivitySerializer(activities, many=True).data,
        })


class ReportView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request):
        try:
            start_day = date.fromisoformat(request.query_params['desde'])
            end_day = date.fromisoformat(request.query_params['hasta'])
        except (KeyError, ValueError) as exc:
            raise ValidationError({'detail': 'Indique fechas válidas en desde y hasta.'}) from exc
        if end_day < start_day:
            raise ValidationError({'hasta': 'Debe ser igual o posterior a desde.'})
        start = timezone.make_aware(datetime.combine(start_day, time.min))
        end = timezone.make_aware(datetime.combine(end_day + timedelta(days=1), time.min))
        activities = ActividadAlimentacion.objects.filter(
            programada_para__gte=start, programada_para__lt=end
        ).select_related(
            'responsable',
            'horario_plan__version_plan__plan__canino',
            'version_plan_snapshot__plan__canino',
            'estancia__canino',
            'cancelada_por',
        )
        if request.query_params.get('canino'):
            activities = activities.filter(
                Q(horario_plan__version_plan__plan__canino_id=request.query_params['canino'])
                | Q(estancia__canino_id=request.query_params['canino'])
            )
        rows = list(activities)
        workbook = Workbook()
        summary = workbook.active
        summary.title = 'Resumen'
        summary.append(['Período', start_day.isoformat(), end_day.isoformat()])
        summary.append(['Categoría', 'Cantidad'])
        for category, label in (
            ('pendiente', 'Pendientes'),
            ('retrasada', 'Retrasadas'),
            ('realizada', 'Realizadas a tiempo'),
            ('cancelada', 'Canceladas por cambio de horario'),
        ):
            summary.append([label, sum(item.categoria_panel == category for item in rows)])
        summary.append(['Total', len(rows)])
        sheet = workbook.create_sheet('Alimentaciones')
        sheet.append([
            'Canino', 'Programada para', 'Ejecutada en', 'Estado', 'Categoría',
            'Responsable', 'Observaciones', 'Motivo del retraso',
        ])
        for activity in rows:
            sheet.append([
                _excel_safe(activity.canino.nombre),
                timezone.localtime(activity.programada_para).isoformat(),
                timezone.localtime(activity.ejecutada_en).isoformat() if activity.ejecutada_en else '',
                _excel_safe(activity.get_estado_display()),
                activity.categoria_panel,
                _excel_safe(activity.responsable.username if activity.responsable else ''),
                _excel_safe(activity.observaciones or ''),
                _excel_safe(activity.motivo_retraso or ''),
            ])
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = 'attachment; filename="cantra-reporte.xlsx"'
        workbook.save(response)
        return response


class AnomalyListView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request):
        scores = PuntuacionAnomalia.objects.select_related(
            'snapshot__actividad__horario_plan__version_plan__plan__canino',
            'snapshot__actividad__version_plan_snapshot__plan__canino',
            'snapshot__actividad__estancia__canino',
            'modelo',
        ).prefetch_related('revision').order_by('-calculada_en')
        if request.query_params.get('pendientes') == 'true':
            active_model = ModeloAnomalia.objects.filter(activo=True).first()
            if not active_model or active_model.estado_operativo != ModeloAnomalia.Estado.ACTIVO:
                scores = scores.none()
            else:
                scores = scores.filter(
                    modelo=active_model,
                    puntuacion__lt=F('modelo__umbral'),
                    revision__isnull=True,
                )
        return Response(AnomalyScoreSerializer(scores, many=True).data)


class SyntheticAnomalyDemoView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request):
        try:
            manifest, evaluation, records, scores, predictions = predict_synthetic_test_set()
            entered_activities = []
            if settings.CANTRA_SYNTHETIC_DEMO_MODE:
                snapshots = SnapshotCaracteristicas.objects.filter(
                    version_esquema=ModeloAnomalia.VERSION_ESQUEMA,
                    actividad__ejecutada_en__isnull=False,
                ).select_related(
                    'actividad__horario_plan__version_plan__plan__canino',
                    'actividad__estancia__canino',
                    'actividad__version_plan_snapshot__plan__canino',
                ).order_by('actividad_id', 'numero_snapshot', 'id')
                latest_by_activity = {}
                for snapshot in snapshots:
                    latest_by_activity[snapshot.actividad_id] = snapshot
                app_snapshots = list(latest_by_activity.values())
                app_predictions = predict_synthetic_snapshots(app_snapshots)
                entered_activities = [
                    {
                        'activity_id': snapshot.actividad_id,
                        'canino_nombre': snapshot.actividad.canino.nombre,
                        'programada_para': snapshot.actividad.programada_para,
                        'estado': snapshot.actividad.estado,
                        'deviation_minutes': snapshot.valores['temporal_offset_minutes'],
                        **prediction,
                    }
                    for snapshot, prediction in zip(app_snapshots, app_predictions)
                ]
        except (DjangoValidationError, OSError, ValueError, KeyError) as exc:
            raise SyntheticDemoUnavailable(
                f'No se pudo ejecutar la demostración sintética: {exc}'
            ) from exc

        return Response({
            'demo_only': True,
            'demo_mode': settings.CANTRA_SYNTHETIC_DEMO_MODE,
            'model_version': manifest['model_version'],
            'feature_schema_version': manifest['feature_schema_version'],
            'threshold': manifest['threshold'],
            'training_records': manifest['partition_counts']['training'],
            'calibration_records': manifest['partition_counts']['calibration'],
            'test_records': len(records),
            'predicted_anomalies': sum(predictions),
            'entered_activities_analyzed': len(entered_activities),
            'entered_activities': entered_activities,
            'metrics': {
                'accuracy': evaluation['accuracy'],
                'balanced_accuracy': evaluation['balanced_accuracy'],
                'precision': evaluation['precision'],
                'recall': evaluation['recall'],
                'f1': evaluation['f1'],
                'roc_auc': evaluation['roc_auc'],
                'real_world_reliable': evaluation['reliable_for_real_world_cantra'],
            },
            'activities': [
                {
                    'id': record['synthetic_activity_id'],
                    'date': record['scheduled_date'],
                    'scenario': record['scenario'],
                    'deviation_minutes': record['signed_deviation_minutes'],
                    'score': float(scores[index]),
                    'predicted_anomaly': bool(predictions[index]),
                }
                for index, record in enumerate(records)
            ],
        })


class AnomalyReviewView(APIView):
    permission_classes = [AdminOnly]

    def post(self, request, score_id):
        serializer = AnomalyReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        score = PuntuacionAnomalia.objects.get(pk=score_id)
        try:
            review_anomaly(
                score,
                serializer.validated_data['decision'],
                serializer.validated_data['comentario'],
                request.user,
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(AnomalyScoreSerializer(score).data, status=status.HTTP_201_CREATED)


class ModelManagementView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request):
        return Response(ModelSerializer(ModeloAnomalia.objects.all(), many=True).data)

    def post(self, request):
        version = request.data.get('version')
        parameters = request.data.get('parametros', {})
        experimental = request.data.get('experimental', False)
        if not isinstance(version, str) or not version.strip():
            raise ValidationError({'version': 'Indique una versión del modelo.'})
        if not isinstance(parameters, dict):
            raise ValidationError({'parametros': 'Debe ser un objeto JSON.'})
        if type(experimental) is not bool:
            raise ValidationError({'experimental': 'Debe ser un valor booleano.'})
        try:
            model = train_anomaly_model(version.strip(), parameters, experimental)
        except (DjangoValidationError, TypeError, ValueError) as exc:
            _raise_validation(exc)
        except IntegrityError as exc:
            raise ValidationError('No se pudo registrar esa versión; verifique que sea única.') from exc
        return Response(ModelSerializer(model).data, status=status.HTTP_201_CREATED)


class ModelConfigurationView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request):
        return Response({
            'minimo_actividades_entrenamiento': settings.CANTRA_ML_MIN_TRAINING_ACTIVITIES,
            'minimo_patrones_entrenamiento_distintos': settings.CANTRA_ML_MIN_DISTINCT_TRAINING_PATTERNS,
            'minimo_actividades_calibracion': settings.CANTRA_ML_MIN_CALIBRATION_ACTIVITIES,
            'minimo_actividades_prueba': settings.CANTRA_ML_MIN_TEST_ACTIVITIES,
            'minimo_etiquetas_evaluacion': settings.CANTRA_ML_MIN_EVALUATION_LABELS,
            'tasa_objetivo_alertas': settings.CANTRA_ML_TARGET_FALSE_ALERT_RATE,
            'limite_retraso_operativo_minutos': settings.CANTRA_OPERATIONAL_DELAY_MINUTES,
        })


class ModelEvaluationView(APIView):
    permission_classes = [AdminOnly]

    def get(self, request, model_id):
        model = ModeloAnomalia.objects.get(pk=model_id)
        scores = PuntuacionAnomalia.objects.filter(modelo=model).select_related(
            'snapshot__actividad__horario_plan__version_plan__plan__canino',
            'snapshot__actividad__version_plan_snapshot__plan__canino',
            'snapshot__actividad__estancia__canino',
        ).prefetch_related('revision')
        test_ids = (model.conjunto_prueba_uri or '').removeprefix('snapshot_ids:')
        if test_ids:
            scores = scores.filter(snapshot_id__in=test_ids.split(','))
        else:
            scores = scores.filter(revision__isnull=False)
        snapshots = []
        for score in scores.order_by('snapshot__calculado_en', 'snapshot_id'):
            try:
                decision = score.revision.decision
            except RevisionAnomalia.DoesNotExist:
                decision = None
            snapshots.append({
                'id': score.snapshot_id,
                'score_id': score.id,
                'actividad_id': score.snapshot.actividad_id,
                'canino': score.snapshot.actividad.canino.nombre,
                'decision': decision,
                'puntuacion': score.puntuacion,
                'clasificacion': score.clasificacion,
            })
        return Response({
            'modelo': ModelSerializer(model).data,
            'snapshots': snapshots,
        })

    def post(self, request, model_id):
        model = ModeloAnomalia.objects.get(pk=model_id)
        ids = request.data.get('snapshot_ids', [])
        if not isinstance(ids, list) or not ids:
            raise ValidationError({'snapshot_ids': 'Indique snapshots para la evaluación.'})
        if any(type(snapshot_id) is not int or snapshot_id < 1 for snapshot_id in ids):
            raise ValidationError({'snapshot_ids': 'Los identificadores deben ser enteros positivos.'})
        if len(set(ids)) != len(ids):
            raise ValidationError({'snapshot_ids': 'No repita snapshots en el conjunto de prueba.'})
        snapshots = SnapshotCaracteristicas.objects.filter(pk__in=ids).order_by('id')
        if snapshots.count() != len(ids):
            raise ValidationError({'snapshot_ids': 'Uno o más snapshots no existen.'})
        try:
            evaluation = evaluate_anomaly_model(model, snapshots)
        except (DjangoValidationError, ValueError) as exc:
            _raise_validation(exc)
        return Response({
            'id': evaluation.id,
            'modelo': evaluation.modelo_id,
            'ejecutada_en': evaluation.ejecutada_en,
            'cantidad_registros': evaluation.cantidad_registros,
            'cantidad_etiquetados': evaluation.cantidad_etiquetados,
            'precision': evaluation.precision_score,
            'recall': evaluation.recall,
            'f1': evaluation.f1_score,
            'balanced_accuracy': evaluation.balanced_accuracy,
            'roc_auc': evaluation.roc_auc,
            'metricas_confiables': evaluation.metricas_confiables,
            'motivo_confiabilidad': evaluation.motivo_confiabilidad,
            'matriz_confusion': {
                'verdaderos_positivos': evaluation.true_positive,
                'falsos_positivos': evaluation.false_positive,
                'verdaderos_negativos': evaluation.true_negative,
                'falsos_negativos': evaluation.false_negative,
            },
        }, status=status.HTTP_201_CREATED)


class ModelActivationView(APIView):
    permission_classes = [AdminOnly]

    def post(self, request, model_id):
        model = ModeloAnomalia.objects.get(pk=model_id)
        try:
            model = activate_anomaly_model(model, request.user)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(ModelSerializer(model).data)
