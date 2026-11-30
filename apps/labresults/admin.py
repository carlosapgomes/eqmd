"""Read-only django admin for laboratory models (design D7)."""

from django.contrib import admin

from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LaboratoryIntegration)
class LaboratoryIntegrationAdmin(ReadOnlyAdmin):
    list_display = ("key", "technical_user", "created_at")


@admin.register(LaboratoryRelease)
class LaboratoryReleaseAdmin(ReadOnlyAdmin):
    list_display = ("patient", "released_at", "integration")


@admin.register(LaboratoryReleaseEvent)
class LaboratoryReleaseEventAdmin(ReadOnlyAdmin):
    list_display = ("patient", "event_datetime", "created_by")


@admin.register(LaboratoryResult)
class LaboratoryResultAdmin(ReadOnlyAdmin):
    list_display = ("current_name", "release", "external_result_id")


@admin.register(LaboratoryResultRevision)
class LaboratoryResultRevisionAdmin(ReadOnlyAdmin):
    list_display = ("result", "revision", "imported_at", "actor")
