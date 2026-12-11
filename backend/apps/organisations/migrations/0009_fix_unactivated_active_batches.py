from django.db import migrations


def revert_unactivated_active_batches(apps, schema_editor):
    """Correct batches that defaulted to ACTIVE without an explicit Super Admin activation record."""
    Batch = apps.get_model("organisations", "Batch")
    Batch.objects.filter(
        lifecycle_status="ACTIVE",
        activated_at__isnull=True,
        activated_by__isnull=True,
    ).update(lifecycle_status="INACTIVE", is_active=False)


class Migration(migrations.Migration):
    dependencies = [
        ("organisations", "0008_batch_timeline_mode"),
    ]

    operations = [
        migrations.RunPython(revert_unactivated_active_batches, migrations.RunPython.noop),
    ]
