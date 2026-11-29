from django.conf import settings
from django.db import models


class LaboratoryIntegration(models.Model):
    """Stable integration namespace and its technical identity (design D1/D2)."""

    key: models.CharField = models.CharField(
        max_length=50, unique=True, default="hgproxy"
    )
    technical_user: models.ForeignKey = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="laboratory_integrations",
    )
    created_at: models.DateTimeField = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "labresults_integration"
        verbose_name = "Integração Laboratorial"
        verbose_name_plural = "Integrações Laboratoriais"

    def __str__(self):
        return f"LaboratoryIntegration({self.key})"
