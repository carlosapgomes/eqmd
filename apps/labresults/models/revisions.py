from typing import ClassVar

from django.conf import settings
from django.db import models

from .releases import LaboratoryResult


class LaboratoryResultRevision(models.Model):
    """Immutable observed payload of one source revision (design D1/D5)."""

    result: models.ForeignKey = models.ForeignKey(
        LaboratoryResult, on_delete=models.PROTECT, related_name="revisions"
    )
    revision: models.PositiveIntegerField = models.PositiveIntegerField()
    name: models.CharField = models.CharField(max_length=500)
    value: models.TextField = models.TextField()
    actor: models.ForeignKey = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="laboratory_revisions",
    )
    # Source publication instant, when the origin supplied one. Null means
    # the origin did not inform it; never derived from imported_at/now.
    published_at: models.DateTimeField = models.DateTimeField(blank=True, null=True)
    content_hash: models.CharField = models.CharField(
        max_length=64, null=True, blank=True
    )
    payload_snapshot: models.JSONField = models.JSONField(null=True, blank=True)
    imported_at: models.DateTimeField = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "labresults_result_revision"
        verbose_name = "Revisão de Resultado Laboratorial"
        verbose_name_plural = "Revisões de Resultado Laboratorial"
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["result", "revision"], name="lab_revision_unique"
            )
        ]
        ordering: ClassVar[list] = ["result_id", "revision"]

    def __str__(self):
        return f"rev {self.revision} of {self.result_id}"
