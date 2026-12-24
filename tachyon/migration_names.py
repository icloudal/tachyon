"""Keep applied migrations recognizable when a file gets another name

Django remembers migrations by their file name. The number is unique within an app, so a recorded migration whose file
is gone belongs to the file with the same number. This also applies to restored backups of an older version
"""

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.db.migrations.recorder import MigrationRecorder


def align(connection) -> int:
    """Rename the records of our own apps to the file names of today, returns how many were changed"""
    recorder = MigrationRecorder(connection)
    if not recorder.has_table():
        return 0
    rows = recorder.migration_qs
    changed = 0
    for app in apps.get_app_configs():
        folder = Path(app.path) / "migrations"
        if not folder.is_relative_to(settings.BASE_DIR) or ".venv" in folder.parts or not folder.is_dir():
            continue
        files = {f.stem[:4]: f.stem for f in folder.glob("[0-9][0-9][0-9][0-9]_*.py")}
        recorded = set(rows.filter(app=app.label).values_list("name", flat=True))
        for name in recorded - set(files.values()):
            today = files.get(name[:4])
            if today and today not in recorded:
                changed += rows.filter(app=app.label, name=name).update(name=today)
    return changed
