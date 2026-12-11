from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0008_postgresql_rls_multi_department"),
        ("organisations", "0005_batch_multi_department"),
        ("students", "0003_studentprofile_department"),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name="batch",
            name="organisatio_departm_efec50_idx",
        ),
        migrations.RemoveField(
            model_name="batch",
            name="department",
        ),
        migrations.AddIndex(
            model_name="batch",
            index=models.Index(fields=["college", "is_active"], name="organisatio_college_603bd8_idx"),
        ),
    ]
