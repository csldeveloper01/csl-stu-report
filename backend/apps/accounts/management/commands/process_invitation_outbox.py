from django.core.management.base import BaseCommand

from apps.accounts.utils import process_pending_invitation_outbox


class Command(BaseCommand):
    help = "Process due pending and retryable failed entries from the PostgreSQL InvitationOutbox."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50, help="Maximum outbox entries to process per run.")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Retry FAILED invitations immediately regardless of next_retry_at backoff.",
        )

    def handle(self, *args, **options):
        summary = process_pending_invitation_outbox(limit=options["limit"], force=options["force"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Outbox processed={summary['processed']} sent={summary['sent']} "
                f"failed={summary['failed']} skipped={summary['skipped']}"
            )
        )
