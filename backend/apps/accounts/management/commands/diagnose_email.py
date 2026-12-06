import json

from django.core.management.base import BaseCommand

from apps.accounts.email_diagnostics import diagnose_email_configuration


class Command(BaseCommand):
    help = "Inspect email runtime configuration without exposing secrets and optionally test SMTP handshake."

    def add_arguments(self, parser):
        parser.add_argument(
            "--probe",
            action="store_true",
            help="Attempt a read-only DNS/TCP/TLS/AUTH handshake (does not send any email).",
        )

    def handle(self, *args, **options):
        report = diagnose_email_configuration(live_probe=options["probe"])
        self.stdout.write(json.dumps(report, indent=2))
