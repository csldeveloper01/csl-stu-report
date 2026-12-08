from django.core.management.base import BaseCommand

from apps.accounts.rls import rls_context
from apps.organisations.lifecycle import complete_expired_batches


class Command(BaseCommand):
    help = "Idempotently mark ACTIVE batches as COMPLETED once their end_date passes in their configured timezone."

    def handle(self, *args, **options):
        with rls_context(role="SYSTEM"):
            completed = complete_expired_batches()
        self.stdout.write(self.style.SUCCESS(f"Completed {completed} expired batch(es)."))
