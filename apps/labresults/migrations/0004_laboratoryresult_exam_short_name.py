# Generated for update-labs-format S1 (lab-008)

from typing import ClassVar

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies: ClassVar[list] = [
        ("labresults", "0003_laboratoryresult_clinical_group"),
    ]

    operations: ClassVar[list] = [
        migrations.AddField(
            model_name="laboratoryresult",
            name="exam_short_name",
            field=models.CharField(blank=True, max_length=500, null=True),
        ),
    ]
