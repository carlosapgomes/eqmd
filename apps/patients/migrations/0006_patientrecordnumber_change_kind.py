"""S2: add transition classification; legacy rows stay unknown (no inference)."""

from typing import ClassVar

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies: ClassVar[list[tuple[str, str]]] = [
        ("patients", "0005_allowedtag_lifecycle_responsibility")
    ]
    operations: ClassVar[list[migrations.AddField]] = [
        migrations.AddField(
            model_name="patientrecordnumber",
            name="change_kind",
            field=models.CharField(
                choices=[
                    ("legacy_unknown", "Desconhecida (legada)"),
                    ("initial", "Inicial"),
                    ("temporary_regularization", "Regularização de temporário"),
                    ("hospital_update", "Atualização hospitalar"),
                    ("error_correction", "Correção de erro"),
                ],
                default="legacy_unknown",
                max_length=32,
                verbose_name="Classificação da Alteração",
            ),
        ),
    ]
