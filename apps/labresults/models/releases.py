from typing import ClassVar

from django.db import models
from django.urls import reverse
from simple_history.models import HistoricalRecords

from apps.events.models import Event

from .integration import LaboratoryIntegration


class LaboratoryRelease(models.Model):
    """One imported release group: integration + patient + exact instant."""

    integration: models.ForeignKey = models.ForeignKey(
        LaboratoryIntegration, on_delete=models.PROTECT, related_name="releases"
    )
    patient: models.ForeignKey = models.ForeignKey(
        "patients.Patient", on_delete=models.PROTECT, related_name="laboratory_releases"
    )
    released_at: models.DateTimeField = models.DateTimeField()
    last_content_update_at: models.DateTimeField = models.DateTimeField(
        null=True, blank=True
    )
    created_at: models.DateTimeField = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "labresults_release"
        verbose_name = "Liberação Laboratorial"
        verbose_name_plural = "Liberações Laboratoriais"
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["integration", "patient", "released_at"],
                name="lab_release_unique_group",
            )
        ]
        indexes: ClassVar[list] = [models.Index(fields=["patient", "-released_at"])]

    def __str__(self):
        return f"LaboratoryRelease({self.patient_id} @ {self.released_at})"


class LaboratoryReleaseEvent(Event):
    """Concrete type-4 Event subclass for an imported release (design D1)."""

    release: ClassVar[models.OneToOneField] = models.OneToOneField(
        LaboratoryRelease,
        on_delete=models.PROTECT,
        related_name="event",
    )

    # Inherited history: emits HistoricalLaboratoryReleaseEvent rows for
    # this MTI subclass (parent-only history emits none for subclasses).
    history = HistoricalRecords(inherit=True)

    class Meta:
        db_table = "labresults_release_event"
        verbose_name = "Evento de Liberação Laboratorial"
        verbose_name_plural = "Eventos de Liberação Laboratorial"

    def save(self, *args, **kwargs):
        self.event_type = self.EXAM_RESULT_EVENT
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("labresults:release_detail", kwargs={"pk": self.pk})

    def get_edit_url(self):
        return None

    def __str__(self):
        return f"Resultados laboratoriais - {self.event_datetime:%d/%m/%Y %H:%M}"


class LaboratoryResult(models.Model):
    """One imported item, deduplicated by external id within an integration."""

    external_result_id: models.UUIDField = models.UUIDField()
    integration: models.ForeignKey = models.ForeignKey(
        LaboratoryIntegration, on_delete=models.PROTECT, related_name="results"
    )
    release: models.ForeignKey = models.ForeignKey(
        LaboratoryRelease, on_delete=models.PROTECT, related_name="results"
    )
    current_name: models.CharField = models.CharField(max_length=500)
    current_value: models.TextField = models.TextField()
    exam_group: models.CharField = models.CharField(
        max_length=50, null=True, blank=True
    )
    exam_group_label: models.CharField = models.CharField(
        max_length=100, null=True, blank=True
    )
    exam_group_order: models.PositiveIntegerField = models.PositiveIntegerField(
        null=True, blank=True
    )
    exam_item_order: models.PositiveIntegerField = models.PositiveIntegerField(
        null=True, blank=True
    )
    exam_short_name: models.CharField = models.CharField(
        max_length=500, null=True, blank=True
    )
    created_at: models.DateTimeField = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "labresults_result"
        verbose_name = "Resultado Laboratorial"
        verbose_name_plural = "Resultados Laboratoriais"
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["integration", "external_result_id"],
                name="lab_result_unique_external",
            )
        ]
        indexes: ClassVar[list] = [models.Index(fields=["release", "current_name"])]

    def __str__(self):
        return f"{self.current_name}: {self.current_value}"
