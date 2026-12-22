"""Backup auf der Kommandozeile einspielen, z. B. auf einem neuen Server ohne Benutzer"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from audit.record import record
from backups import service


class Command(BaseCommand):
    help = "Verschlüsseltes Backup (.tbk) einspielen; ersetzt den kompletten Stand der Datenbank"

    def add_arguments(self, parser):
        parser.add_argument("datei", help="Name im Backup-Ordner oder Pfad zu einer .tbk-Datei")
        parser.add_argument("--yes", action="store_true", help="Ohne Rückfrage")

    def handle(self, *args, **options):
        raw = options["datei"]
        try:
            info = service.from_file(Path(raw)) if "/" in raw else service.get(raw)
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        with connection.cursor() as cursor:
            tables = connection.introspection.table_names(cursor)
        name = connection.settings_dict["NAME"]
        self.stdout.write(f"{info.name} vom {info.created_at:%d.%m.%Y %H:%M}, Version {info.version}")
        # Leere Datenbank (neuer Server): es gibt nichts zu sichern
        used = "accounts_user" in tables
        if not options["yes"]:
            self.stdout.write(f"Ersetzt den kompletten Stand der Datenbank «{name}» ({len(tables)} Tabellen)")
            if input("Zum Fortfahren «ja» eingeben: ").strip().lower() != "ja":
                raise CommandError("Abgebrochen, nichts geändert")
        try:
            service.restore(info, safety_backup=used, user="Kommandozeile")
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        record("backup.restored", target=info.name, data={"via": "Kommandozeile"})
        self.stdout.write("Eingespielt, Migrationen ausgeführt. Bitte Web, Worker und Beat neu starten")
