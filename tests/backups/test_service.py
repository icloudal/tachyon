import re

import psycopg
import pytest
from django.conf import settings

from backups import service

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def backup_dir(tmp_path, settings):
    settings.TACHYON_BACKUP_DIR = str(tmp_path / "backups")
    settings.TACHYON_BACKUP_KEEP = 10
    return tmp_path / "backups"


def test_create_is_encrypted_and_listed(backup_dir):
    from django.contrib.auth import get_user_model

    get_user_model().objects.create_user(username="sichtbar-im-dump", password="x" * 20)
    info = service.create("manuell", user="admin")
    assert re.fullmatch(r"tachyon-\d{8}-\d{6}(-\d+)?\.tbk", info.name)
    raw = info.path.read_bytes()
    assert raw.startswith(service.MAGIC)
    assert b"sichtbar-im-dump" not in raw and b"PGDMP" not in raw
    assert (info.path.stat().st_mode & 0o777) == 0o600
    assert (backup_dir.stat().st_mode & 0o777) == 0o700
    listed = service.list_backups()
    assert [b.name for b in listed] == [info.name]
    assert listed[0].reason == "manuell" and listed[0].created_by == "admin" and listed[0].size > 0


def test_decrypt_roundtrip_and_tamper_detected(tmp_path):
    info = service.create("manuell")
    out = tmp_path / "plain.dump"
    service.decrypt_to(info, out)
    assert out.read_bytes().startswith(b"PGDMP")
    data = bytearray(info.path.read_bytes())
    data[-5] ^= 1
    info.path.write_bytes(bytes(data))
    with pytest.raises(service.BackupError, match="beschädigt oder mit anderem Schlüssel"):
        service.decrypt_to(info, tmp_path / "x.dump")


def test_header_tamper_detected(tmp_path):
    info = service.create("manuell")
    raw = info.path.read_bytes().replace(b'"manuell"', b'"manuelX"')
    info.path.write_bytes(raw)
    with pytest.raises(service.BackupError):
        service.decrypt_to(service.get(info.name), tmp_path / "x.dump")


def test_rotation_keeps_at_most_keep(settings):
    settings.TACHYON_BACKUP_KEEP = 3
    names = [service.create("auto").name for _ in range(5)]
    left = [b.name for b in service.list_backups()]
    assert len(left) == 3 and left == list(reversed(names))[:3]


@pytest.mark.parametrize("bad", ["../etc/passwd", "tachyon-20261219-120000.tbk/../x", "x.tbk", "/var/a.tbk", ""])
def test_names_validated(bad):
    with pytest.raises(service.BackupError):
        service.get(bad)


def test_foreign_files_ignored(backup_dir):
    service.create("manuell")
    (backup_dir / "notiz.txt").write_text("x")
    (backup_dir / "tachyon-20200101-000000.tbk").write_bytes(b"kein backup")
    assert len(service.list_backups()) == 1


def test_restore_into_separate_database(tmp_path):
    from django.contrib.auth import get_user_model

    get_user_model().objects.create_user(username="vor-dem-backup", password="x" * 20)
    info = service.create("manuell")
    db = settings.DATABASES["default"]
    target = "tachyon_restore_probe"
    params = {"host": db["HOST"], "port": db.get("PORT") or 5432, "user": db["USER"], "password": db["PASSWORD"]}
    try:
        with psycopg.connect(dbname="postgres", autocommit=True, **params) as c:
            c.execute(f"DROP DATABASE IF EXISTS {target}")
            c.execute(f"CREATE DATABASE {target}")
    except psycopg.Error as exc:
        pytest.skip(f"keine Rechte für CREATE DATABASE: {exc}")
    try:
        service.restore(info, database=target, safety_backup=False)
        with psycopg.connect(dbname=target, **params) as c:
            names = [r[0] for r in c.execute("SELECT username FROM accounts_user")]
        assert "vor-dem-backup" in names
    finally:
        with psycopg.connect(dbname="postgres", autocommit=True, **params) as c:
            c.execute(f"DROP DATABASE IF EXISTS {target}")


def test_management_command(settings):
    from django.core.management import call_command

    settings.TACHYON_BACKUP_KEEP = 2
    for _ in range(3):
        call_command("tachyon_backup")
    assert len(service.list_backups()) == 2


@pytest.fixture
def probe_db():
    """Eigene leere Datenbank, wie auf einem neuen Server"""
    db = settings.DATABASES["default"]
    name = "tachyon_restore_probe2"
    params = {"host": db["HOST"], "port": db.get("PORT") or 5432, "user": db["USER"], "password": db["PASSWORD"]}
    try:
        with psycopg.connect(dbname="postgres", autocommit=True, **params) as c:
            c.execute(f"DROP DATABASE IF EXISTS {name}")
            c.execute(f"CREATE DATABASE {name}")
    except psycopg.Error as exc:
        pytest.skip(f"keine Rechte für CREATE DATABASE: {exc}")
    yield name, params
    with psycopg.connect(dbname="postgres", autocommit=True, **params) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name}")


def test_restore_removes_newer_tables_and_is_atomic(probe_db):
    """Tabellen einer neueren Version bleiben nicht stehen (sonst scheitern danach die Migrationen)"""
    name, params = probe_db
    info = service.create("manuell")
    service.restore(info, database=name, safety_backup=False)
    with psycopg.connect(dbname=name, autocommit=True, **params) as c:
        before = c.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0]
        c.execute("CREATE TABLE neuer_als_backup (id serial PRIMARY KEY, u int REFERENCES accounts_user(id))")
    service.restore(info, database=name, safety_backup=False)
    with psycopg.connect(dbname=name, **params) as c:
        rows = [r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")]
    assert "neuer_als_backup" not in rows and len(rows) == before


def test_from_file_reads_foreign_folder(tmp_path):
    info = service.create("manuell")
    copy = tmp_path / "kopie.tbk"
    copy.write_bytes(info.path.read_bytes())
    assert service.from_file(copy).created_at == info.created_at
    (tmp_path / "x.tbk").write_bytes(b"nichts")
    with pytest.raises(service.BackupError):
        service.from_file(tmp_path / "x.tbk")


def test_restore_command_needs_confirmation(monkeypatch):
    from django.core.management import CommandError, call_command

    info = service.create("manuell")
    called = []
    monkeypatch.setattr(service, "restore", lambda *a, **k: called.append(k))
    monkeypatch.setattr("builtins.input", lambda _p: "nein")
    with pytest.raises(CommandError):
        call_command("tachyon_restore", info.name)
    assert not called
    call_command("tachyon_restore", info.name, "--yes")
    assert called and called[0]["safety_backup"] is True
