from django.core.management.base import BaseCommand

from apps.attendance.cleanup import cleanup_expired_attendance_photos


class Command(BaseCommand):
    help = "Physically delete expired tutor attendance photographs (36h retention) from Neon Object Storage."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=200, help="Maximum expired objects to process per run.")

    def handle(self, *args, **options):
        summary = cleanup_expired_attendance_photos(batch_limit=options["limit"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Attendance photo cleanup complete: processed={summary['processed']}, "
                f"deleted={summary['deleted']}, failed={summary['failed']}"
            )
        )
