from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    ActivityCorrectionView,
    ActivityExecutionView,
    ActivityListView,
    AnomalyListView,
    AnomalyReviewView,
    CaninoDeactivateView,
    CaninoViewSet,
    CsrfView,
    CurrentUserView,
    DashboardView,
    EstanciaDetailView,
    EstanciaListCreateView,
    LoginView,
    LogoutView,
    ModelEvaluationView,
    ModelActivationView,
    ModelConfigurationView,
    ModelManagementView,
    PlanAndStayCreateView,
    PlanDetailView,
    PlanListCreateView,
    ReportView,
    ResponsibleListView,
    RestriccionDeactivateView,
    RestriccionViewSet,
    SyntheticAnomalyDemoView,
    UserManagementView,
)


router = DefaultRouter()
router.register('caninos', CaninoViewSet, basename='caninos')
router.register('restricciones', RestriccionViewSet, basename='restricciones')

urlpatterns = [
    path('csrf/', CsrfView.as_view(), name='csrf'),
    path('auth/login/', LoginView.as_view(), name='login'),
    path('auth/logout/', LogoutView.as_view(), name='logout'),
    path('auth/me/', CurrentUserView.as_view(), name='current-user'),
    path('usuarios/', UserManagementView.as_view(), name='users'),
    path('usuarios/<int:user_id>/', UserManagementView.as_view(), name='user-detail'),
    path('responsables/', ResponsibleListView.as_view(), name='responsibles'),
    path('caninos/<int:canino_id>/baja/', CaninoDeactivateView.as_view(), name='canino-deactivate'),
    path(
        'restricciones/<int:restriction_id>/desactivar/',
        RestriccionDeactivateView.as_view(),
        name='restriction-deactivate',
    ),
    path('planes/', PlanListCreateView.as_view(), name='plans'),
    path('planes/con-estancia/', PlanAndStayCreateView.as_view(), name='plan-with-stay'),
    path('planes/<int:plan_id>/', PlanDetailView.as_view(), name='plan-detail'),
    path('estancias/', EstanciaListCreateView.as_view(), name='stays'),
    path('estancias/<int:estancia_id>/', EstanciaDetailView.as_view(), name='stay-detail'),
    path('actividades/', ActivityListView.as_view(), name='activities'),
    path('actividades/hoy/', DashboardView.as_view(), name='dashboard'),
    path(
        'actividades/<int:activity_id>/ejecutar/',
        ActivityExecutionView.as_view(),
        name='activity-execute',
    ),
    path(
        'actividades/<int:activity_id>/corregir/',
        ActivityCorrectionView.as_view(),
        name='activity-correct',
    ),
    path('reportes/alimentacion.xlsx', ReportView.as_view(), name='feeding-report'),
    path('anomalias/', AnomalyListView.as_view(), name='anomalies'),
    path('anomalias/demo/', SyntheticAnomalyDemoView.as_view(), name='synthetic-anomaly-demo'),
    path(
        'anomalias/<int:score_id>/revision/',
        AnomalyReviewView.as_view(),
        name='anomaly-review',
    ),
    path('modelos/', ModelManagementView.as_view(), name='models'),
    path('modelos/configuracion/', ModelConfigurationView.as_view(), name='model-configuration'),
    path(
        'modelos/<int:model_id>/activar/',
        ModelActivationView.as_view(),
        name='model-activate',
    ),
    path(
        'modelos/<int:model_id>/evaluaciones/',
        ModelEvaluationView.as_view(),
        name='model-evaluation',
    ),
    path('', include(router.urls)),
]
