from datetime import UTC, datetime
from typing import ClassVar
from uuid import UUID

from django.db import models
from django.urls import reverse
from django.utils import timezone
from simple_history.models import HistoricalRecords

from apps.events.models import Event

from .integration import LaboratoryIntegration


def compute_group_key(
    category: str,
    released_at: datetime,
    external_result_id: UUID | str | None = None,
) -> str:
    """Compute the category-aware release group key (lab:<utc_iso> or item:<uuid>)."""
    if category == "laboratory":
        if timezone.is_naive(released_at):
            raise ValueError("released_at must be timezone-aware")
        return f"lab:{released_at.astimezone(UTC).isoformat()}"
    if category in ("imaging", "pathology", "other"):
        if external_result_id is None:
            raise ValueError(f"external_result_id is required for category={category}")
        return f"item:{external_result_id}"
    raise ValueError(f"Unsupported laboratory release category: {category}")


class LaboratoryRelease(models.Model):
    """One imported release group: integration + patient + category-aware group_key."""

    class Category(models.TextChoices):
        LABORATORY = "laboratory", "Laboratório"
        IMAGING = "imaging", "Bioimagem"
        PATHOLOGY = "pathology", "Anatomia Patológica"
        OTHER = "other", "Outros"

    class ReleasedAtPrecision(models.TextChoices):
        MINUTE = "minute", "Minuto"
        DATE = "date", "Data"

    integration: models.ForeignKey = models.ForeignKey(
        LaboratoryIntegration, on_delete=models.PROTECT, related_name="releases"
    )
    patient: models.ForeignKey = models.ForeignKey(
        "patients.Patient", on_delete=models.PROTECT, related_name="laboratory_releases"
    )
    released_at: models.DateTimeField = models.DateTimeField()
    category: models.CharField = models.CharField(
        max_length=32,
        choices=Category.choices,
        default=Category.LABORATORY,
    )
    released_at_precision: models.CharField = models.CharField(
        max_length=16,
        choices=ReleasedAtPrecision.choices,
        default=ReleasedAtPrecision.MINUTE,
    )
    group_key: models.CharField = models.CharField(max_length=128)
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
                fields=["integration", "patient", "group_key"],
                name="lab_release_unique_group_key",
            )
        ]
        indexes: ClassVar[list] = [models.Index(fields=["patient", "-released_at"])]

    def save(self, *args, **kwargs):
        if (
            not self.group_key
            and self.category == self.Category.LABORATORY
            and self.released_at is not None
        ):
            self.group_key = compute_group_key(self.category, self.released_at)
        super().save(*args, **kwargs)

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
    identity_mode: models.CharField = models.CharField(
        max_length=32, default="natural-v1"
    )
    category: models.CharField = models.CharField(
        max_length=32,
        choices=LaboratoryRelease.Category.choices,
        default=LaboratoryRelease.Category.LABORATORY,
    )
    modality: models.CharField = models.CharField(max_length=16, null=True, blank=True)
    source_key: models.CharField = models.CharField(
        max_length=128, null=True, blank=True
    )
    solicitation_id: models.CharField = models.CharField(
        max_length=64, null=True, blank=True
    )
    item_seq: models.PositiveIntegerField = models.PositiveIntegerField(
        null=True, blank=True
    )
    service_unit: models.CharField = models.CharField(
        max_length=255, null=True, blank=True
    )
    material: models.CharField = models.CharField(max_length=255, null=True, blank=True)
    status: models.CharField = models.CharField(max_length=32, null=True, blank=True)
    origin: models.CharField = models.CharField(max_length=128, null=True, blank=True)
    order_date: models.DateField = models.DateField(null=True, blank=True)
    received_at: models.DateTimeField = models.DateTimeField(null=True, blank=True)
    released_at_precision: models.CharField = models.CharField(
        max_length=16,
        choices=LaboratoryRelease.ReleasedAtPrecision.choices,
        default=LaboratoryRelease.ReleasedAtPrecision.MINUTE,
    )
    analytes: models.JSONField = models.JSONField(default=list, blank=True)
    report_text: models.TextField = models.TextField(default="", blank=True)
    diagnostic_impression: models.TextField = models.TextField(null=True, blank=True)
    notes: models.TextField = models.TextField(null=True, blank=True)
    reported_by: models.CharField = models.CharField(
        max_length=500, null=True, blank=True
    )
    content_hash: models.CharField = models.CharField(
        max_length=64, null=True, blank=True
    )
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
