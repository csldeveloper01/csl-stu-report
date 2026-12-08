from django.db import migrations


def sync_existing_batch_lifecycle(apps, schema_editor):
    Batch = apps.get_model("organisations", "Batch")
    Batch.objects.filter(is_active=False).update(lifecycle_status="INACTIVE")
    Batch.objects.filter(is_active=True).update(lifecycle_status="ACTIVE")


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("organisations", "0002_batch_activated_at_batch_activated_by_and_more"),
    ]

    operations = [
        migrations.RunPython(sync_existing_batch_lifecycle, reverse_code=noop_reverse),
    ]
