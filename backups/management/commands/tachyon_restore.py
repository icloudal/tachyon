"""Backup auf der Kommandozeile einspielen, z. B. auf einem neuen Server ohne Benutzer"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from audit.record import record
from backups import service


class Command(BaseCommand):
    help = "Restore an encrypted backup (.tbk). Replaces everything in the database"

    def add_arguments(self, parser):
        parser.add_argument("file", help="Name in the backup folder or path of a .tbk file")
        parser.add_argument("--yes", action="store_true", help="Do not ask")

    def handle(self, *args, **options):
        raw = options["file"]
        try:
            info = service.from_file(Path(raw)) if "/" in raw else service.get(raw)
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        with connection.cursor() as cursor:
            tables = connection.introspection.table_names(cursor)
        name = connection.settings_dict["NAME"]
        created = timezone.localtime(info.created_at)
        self.stdout.write(f"{info.name}, created {created:%Y-%m-%d %H:%M}, version {info.version}")
        # Leere Datenbank (neuer Server): es gibt nichts zu sichern
        used = "accounts_user" in tables
        if not options["yes"]:
            self.stdout.write(f'This replaces everything in the database "{name}" ({len(tables)} tables)')
            if input('Type "yes" to continue: ').strip().lower() != "yes":
                raise CommandError("Canceled, nothing changed")
        try:
            service.restore(info, safety_backup=used, user="CLI")
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        record("backup.restored", target=info.name, data={"via": "CLI"})
        self.stdout.write("Restored and migrated. Please restart web, worker and beat")
