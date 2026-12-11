import uuid

from django.db import migrations, models
import django.db.models.deletion


def migrate_batch_departments_forward(apps, schema_editor):
    Batch = apps.get_model("organisations", "Batch")
    BatchDepartment = apps.get_model("organisations", "BatchDepartment")
    for batch in Batch.objects.select_related("department").all():
        if batch.department_id:
            batch.college_id = batch.department.college_id
            batch.save(update_fields=["college"])
            BatchDepartment.objects.get_or_create(
                batch_id=batch.id,
                department_id=batch.department_id,
            )


class Migration(migrations.Migration):

    dependencies = [
        ("organisations", "0004_batch_duration_days"),
    ]

    operations = [
        migrations.AddField(
            model_name="batch",
            name="college",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="batches",
                to="organisations.college",
            ),
        ),
        migrations.CreateModel(
            name="BatchDepartment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="batch_departments",
                        to="organisations.batch",
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="department_batches",
                        to="organisations.department",
                    ),
                ),
            ],
            options={
                "ordering": ["department__name"],
            },
        ),
        migrations.AddConstraint(
            model_name="batchdepartment",
            constraint=models.UniqueConstraint(fields=("batch", "department"), name="uniq_batch_department"),
        ),
        migrations.AddIndex(
            model_name="batchdepartment",
            index=models.Index(fields=["department", "batch"], name="organisatio_departm_310d0c_idx"),
        ),
        migrations.AddField(
            model_name="batch",
            name="departments",
            field=models.ManyToManyField(
                related_name="batches",
                through="organisations.BatchDepartment",
                to="organisations.department",
            ),
        ),
        migrations.RunPython(migrate_batch_departments_forward, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="batch",
            name="college",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="batches",
                to="organisations.college",
            ),
        ),
    ]
