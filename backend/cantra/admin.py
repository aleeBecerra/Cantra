from django.contrib import admin

from .models import (
    ActividadAlimentacion,
    CambioActividad,
    Canino,
    EvaluacionModelo,
    HorarioPlan,
    ModeloAnomalia,
    PlanAlimentacion,
    PuntuacionAnomalia,
    RestriccionCanina,
    RevisionAnomalia,
    SnapshotCaracteristicas,
    VersionPlan,
)


@admin.register(Canino)
class CaninoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'codigo_identificacion', 'activo', 'creado_en')
    list_filter = ('activo',)
    search_fields = ('nombre', 'codigo_identificacion')

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ActividadAlimentacion)
class ActividadAdmin(admin.ModelAdmin):
    list_display = ('canino', 'programada_para', 'estado', 'responsable')
    list_filter = ('estado', 'programada_para')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return True

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]


class ImmutableRecordAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return True

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]


for model in (
    RestriccionCanina,
    PlanAlimentacion,
    VersionPlan,
    HorarioPlan,
    CambioActividad,
    SnapshotCaracteristicas,
    ModeloAnomalia,
    PuntuacionAnomalia,
    RevisionAnomalia,
    EvaluacionModelo,
):
    admin.site.register(model, ImmutableRecordAdmin)
