import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from tachyon.migration_names import align


@pytest.mark.django_db
def test_recorded_migrations_follow_renamed_files():
    rows = MigrationRecorder(connection).migration_qs
    today = rows.get(app="mfa", name__startswith="0001_").name
    before = set(rows.values_list("app", "name"))
    rows.filter(app="mfa", name=today).update(name="0001_former_name")
    call_command("migrate", verbosity=0)
    assert set(rows.values_list("app", "name")) == before
    assert align(connection) == 0


@pytest.mark.django_db
def test_other_apps_and_newer_versions_stay():
    rows = MigrationRecorder(connection).migration_qs
    rows.create(app="mfa", name="9999_from_a_newer_version")
    rows.create(app="removed_app", name="0001_initial")
    assert align(connection) == 0
    assert rows.filter(app="mfa", name="9999_from_a_newer_version").exists()
