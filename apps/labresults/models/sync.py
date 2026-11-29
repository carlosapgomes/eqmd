from typing import ClassVar

from django.db import models

from .integration import LaboratoryIntegration


class LaboratorySyncState(models.Model):
    """Per-admission/record synchronization context and durable cursor (design D1)."""

    class Phase(models.TextChoices):
        BOOTSTRAP = "bootstrap", "Bootstrap"
        READY = "ready", "Pronto"

    integration: models.ForeignKey = models.ForeignKey(
        LaboratoryIntegration,
        on_delete=models.PROTECT,
        related_name="sync_states",
    )
    patient: models.ForeignKey = models.ForeignKey(
        "patients.Patient",
        on_delete=models.PROTECT,
        related_name="laboratory_sync_states",
    )
    eqmd_admission: models.ForeignKey = models.ForeignKey(
        "patients.PatientAdmission",
        on_delete=models.PROTECT,
        related_name="laboratory_sync_states",
    )
    admission_started_at: models.DateTimeField = models.DateTimeField()
    normalized_record: models.CharField = models.CharField(max_length=50)
    phase: models.CharField = models.CharField(
        max_length=20,
        choices=Phase.choices,
        default=Phase.BOOTSTRAP,
    )
    changes_cursor: models.TextField = models.TextField(null=True, blank=True)
    generation: models.PositiveIntegerField = models.PositiveIntegerField(default=1)
    last_attempt_at: models.DateTimeField = models.DateTimeField(null=True, blank=True)
    last_attempt_status: models.CharField = models.CharField(
        max_length=32, blank=True, default=""
    )
    last_error_code: models.CharField = models.CharField(
        max_length=64, blank=True, default=""
    )
    last_success_at: models.DateTimeField = models.DateTimeField(null=True, blank=True)
    last_source_data_state: models.CharField = models.CharField(
        max_length=32, blank=True, default=""
    )
    last_coverage_before: models.DateTimeField = models.DateTimeField(
        null=True, blank=True
    )
    created_at: models.DateTimeField = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "labresults_sync_state"
        verbose_name = "Estado de Sincronização Laboratorial"
        verbose_name_plural = "Estados de Sincronização Laboratorial"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=[
                    "integration",
                    "patient",
                    "eqmd_admission",
                    "admission_started_at",
                    "normalized_record",
                ],
                name="lab_sync_state_unique_context",
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["integration", "patient", "-updated_at"]),
            models.Index(fields=["patient", "phase"]),
        ]

    def __str__(self) -> str:
        patient_id = getattr(self, "patient_id", None)
        admission_id = getattr(self, "eqmd_admission_id", None)
        return f"LaboratorySyncState({patient_id}, {admission_id}, {self.phase})"
