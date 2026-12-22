from django.core.management.base import BaseCommand, CommandError

from audit.record import record
from backups import service


class Command(BaseCommand):
    help = "Verschlüsseltes Datenbank-Backup erstellen und alte Backups rotieren (für CronJob oder Cron)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--if-due",
            action="store_true",
            help="Nur wenn die eingestellte Uhrzeit erreicht ist und heute noch kein automatisches Backup lief",
        )

    def handle(self, *args, **options):
        if options["if_due"]:
            from systemconfig.runtime import get

            if not get().beat_backup or not service.due():
                self.stdout.write("Kein Backup fällig")
                return
        try:
            info = service.create("automatisch")
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        record("backup.created", target=info.name, data={"reason": "automatisch", "size": info.size})
        self.stdout.write(f"Backup {info.name} erstellt ({info.size} Byte)")
