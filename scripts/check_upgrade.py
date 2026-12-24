#!/usr/bin/env python3
"""Sind nach einem Update noch alle Daten da? Vorher «save DATEI» mit der alten Version, nach migrate «compare DATEI»

Verglichen wird die Zahl der Zeilen jeder Tabelle. Danach muss sich jedes Geheimnis entschlüsseln und jede Seite öffnen
lassen. Läuft im Ordner der jeweiligen Version (die alte kennt dieses Skript nicht)
"""

import json
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyon.settings")

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

# Verwaltet Django selbst, ändert sich mit jeder Version
IGNORE = {"django_migrations", "django_content_type", "auth_permission", "django_session"}


def counts() -> dict[str, int]:
    out = {}
    with connection.cursor() as cur:
        for table in sorted(set(connection.introspection.table_names(cur)) - IGNORE):
            cur.execute(f"SELECT count(*) FROM {connection.ops.quote_name(table)}")  # noqa: S608  # nosec B608
            out[table] = cur.fetchone()[0]
    return out


def secrets() -> tuple[int, list[str]]:
    from backups.models import BackupTarget
    from credentials.models import Credential

    found, bad = 0, []
    for model, read in ((Credential, "reveal"), (BackupTarget, "reveal_secret")):
        for obj in model.objects.exclude(key_id=""):
            if getattr(obj, "store_id", None):
                continue  # liegt in einem externen Tresor
            found += 1
            try:
                getattr(obj, read)()
            except Exception as exc:  # noqa: BLE001
                bad.append(f"{model.__name__} {obj.pk}: {type(exc).__name__}")
    return found, bad


def pages() -> tuple[int, list[str]]:
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.test import Client

    from projects.models import Project
    from runs.models import Run

    settings.ALLOWED_HOSTS = ["testserver"]
    client = Client(raise_request_exception=False)
    client.force_login(get_user_model().objects.filter(is_superuser=True, is_active=True).first())
    paths = ["/", "/projekte/", "/verwaltung/backups/", "/verwaltung/benutzer/", "/verwaltung/pruefprotokoll/"]
    parts = ("", "vorlagen/", "laeufe/", "workflows/", "zeitplaene/", "zeitplaene/monat", "inventare/", "kanban/")
    parts += ("repositories/", "zugangsdaten/", "environments/", "mitglieder", "pruefprotokoll/")
    for project in Project.objects.all():
        paths += [f"/projekte/{project.slug}/{part}" for part in parts]
        if run := Run.objects.filter(project=project).order_by("-pk").first():
            paths.append(f"/projekte/{project.slug}/laeufe/{run.pk}/")
    return len(paths), [f"{p}: HTTP {s}" for p in paths if (s := client.get(p).status_code) != 200]


def compare(before: dict[str, int]) -> int:
    now = counts()
    bad = [f"{t}: vorher {n}, jetzt {now.get(t, 'Tabelle fehlt')}" for t, n in before.items() if now.get(t) != n]
    n_secrets, bad_secrets = secrets()
    n_pages, bad_pages = pages()
    bad += bad_secrets + bad_pages
    for line in bad:
        print("✗", line)
    rows = sum(before.values())
    print(f"{rows} Zeilen in {len(before)} Tabellen, {n_secrets} Geheimnisse, {n_pages} Seiten: {len(bad)} Probleme")
    return 1 if bad else 0


if __name__ == "__main__":
    action, path = sys.argv[1:]
    if action == "save":
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(counts(), fh)
    else:
        with open(path, encoding="utf-8") as fh:
            sys.exit(compare(json.load(fh)))
