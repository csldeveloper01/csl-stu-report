from django.db import migrations, models
import django.db.models.deletion


def migrate_student_departments_forward(apps, schema_editor):
    StudentProfile = apps.get_model("students", "StudentProfile")
    for sp in StudentProfile.objects.select_related("batch").all():
        if sp.batch_id and sp.batch.department_id:
            sp.department_id = sp.batch.department_id
            sp.save(update_fields=["department"])


class Migration(migrations.Migration):

    dependencies = [
        ("organisations", "0005_batch_multi_department"),
        ("students", "0002_studentprofile_mobile_number"),
    ]

    operations = [
        migrations.AddField(
            model_name="studentprofile",
            name="department",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="students",
                to="organisations.department",
            ),
        ),
        migrations.RunPython(migrate_student_departments_forward, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="studentprofile",
            name="department",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="students",
                to="organisations.department",
            ),
        ),
        migrations.AddIndex(
            model_name="studentprofile",
            index=models.Index(fields=["batch", "department"], name="students_st_batch_i_f6a66b_idx"),
        ),
    ]
