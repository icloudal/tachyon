from django.core.management.base import BaseCommand, CommandError

from audit.record import record
from backups import service


class Command(BaseCommand):
    help = "Verschlüsseltes Datenbank-Backup erstellen und alte Backups rotieren (für CronJob oder Cron)"

    def handle(self, *args, **options):
        try:
            info = service.create("automatisch")
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        record("backup.created", target=info.name, data={"reason": "automatisch", "size": info.size})
        self.stdout.write(f"Backup {info.name} erstellt ({info.size} Byte)")
