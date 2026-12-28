# Generated for adapt-hgproxy-pol-v1-exam-sync S1

from datetime import UTC
from typing import ClassVar

from django.db import migrations, models


def backfill_release_group_keys(apps, schema_editor) -> None:
    """Populate category, precision, and lab:<utc_iso> group_key on existing rows."""
    LaboratoryRelease = apps.get_model("labresults", "LaboratoryRelease")
    batch = []
    for release in LaboratoryRelease.objects.all().iterator(chunk_size=500):
        release.category = "laboratory"
        release.released_at_precision = "minute"
        release.group_key = f"lab:{release.released_at.astimezone(UTC).isoformat()}"
        batch.append(release)
        if len(batch) >= 500:
            LaboratoryRelease.objects.bulk_update(
                batch, ["category", "released_at_precision", "group_key"]
            )
            batch.clear()
    if batch:
        LaboratoryRelease.objects.bulk_update(
            batch, ["category", "released_at_precision", "group_key"]
        )


class Migration(migrations.Migration):
    dependencies: ClassVar[list] = [
        ("labresults", "0004_laboratoryresult_exam_short_name"),
    ]

    operations: ClassVar[list] = [
        migrations.AddField(
            model_name="laboratoryrelease",
            name="category",
            field=models.CharField(
                choices=[
                    ("laboratory", "Laboratório"),
                    ("imaging", "Bioimagem"),
                    ("pathology", "Anatomia Patológica"),
                    ("other", "Outros"),
                ],
                default="laboratory",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="laboratoryrelease",
            name="released_at_precision",
            field=models.CharField(
                choices=[("minute", "Minuto"), ("date", "Data")],
                default="minute",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="laboratoryrelease",
            name="group_key",
            field=models.CharField(max_length=128, null=True),
        ),
        migrations.RunPython(
            backfill_release_group_keys,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="laboratoryrelease",
            name="group_key",
            field=models.CharField(max_length=128),
        ),
        migrations.RemoveConstraint(
            model_name="laboratoryrelease",
            name="lab_release_unique_group",
        ),
        migrations.AddConstraint(
            model_name="laboratoryrelease",
            constraint=models.UniqueConstraint(
                fields=("integration", "patient", "group_key"),
                name="lab_release_unique_group_key",
            ),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="analytes",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="category",
            field=models.CharField(
                choices=[
                    ("laboratory", "Laboratório"),
                    ("imaging", "Bioimagem"),
                    ("pathology", "Anatomia Patológica"),
                    ("other", "Outros"),
                ],
                default="laboratory",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="content_hash",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="diagnostic_impression",
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="identity_mode",
            field=models.CharField(default="natural-v1", max_length=32),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="item_seq",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="material",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="modality",
            field=models.CharField(blank=True, max_length=16, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="notes",
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="order_date",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="origin",
            field=models.CharField(blank=True, max_length=128, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="received_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="released_at_precision",
            field=models.CharField(
                choices=[("minute", "Minuto"), ("date", "Data")],
                default="minute",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="report_text",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="reported_by",
            field=models.CharField(blank=True, max_length=500, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="service_unit",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="solicitation_id",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="source_key",
            field=models.CharField(blank=True, max_length=128, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresult",
            name="status",
            field=models.CharField(blank=True, max_length=32, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresultrevision",
            name="content_hash",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="laboratoryresultrevision",
            name="payload_snapshot",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
