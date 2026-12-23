"""Verschlüsselte Datenbank-Backups mit Rotation

Format einer .tbk-Datei: MAGIC, eine Kopfzeile (JSON, Klartext, durch AES-GCM als AAD geschützt) und danach
Nonce + Chiffrat des pg_dump (custom format). Der Schlüssel wird per HKDF aus dem aktuellen
TACHYON_ENCRYPTION_KEYS-Eintrag abgeleitet (eigener Zweck, nicht derselbe Schlüssel wie für Credentials).
Ohne diesen Schlüssel lässt sich ein Backup weder lesen noch unbemerkt verändern
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from credentials.crypto import parse_keys
from systemconfig import runtime
from tachyon.branding import APP_VERSION

MAGIC = b"TACHYON-BACKUP-1\n"
NONCE_BYTES = 12
NAME_RE = re.compile(r"^tachyon-\d{8}-\d{6}(-\d{1,3})?\.tbk$")
MAX_HEADER = 4096
DUMP_TIMEOUT = 1800


class BackupError(Exception):
    pass


@dataclass
class BackupInfo:
    name: str
    path: Path
    size: int
    created_at: datetime
    reason: str
    created_by: str
    version: str
    key_id: str

    @property
    def reason_label(self) -> str:
        """Im Kopf der Datei steht der Anlass deutsch, angezeigt wird er in der Sprache der Person"""
        fixed = {"manuell": _("Manuell"), "automatisch": _("Automatisch")}
        if self.reason.startswith("vor Wiederherstellung von "):
            return _("Vor Wiederherstellung von %(name)s") % {"name": self.reason.rpartition(" ")[2]}
        return fixed.get(self.reason, self.reason)


def backup_dir() -> Path:
    raw = getattr(settings, "TACHYON_BACKUP_DIR", "")
    if not raw:
        raise BackupError(_("Kein Backup-Ordner konfiguriert (TACHYON_BACKUP_DIR)"))
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except PermissionError:
        pass  # Volume-Wurzel gehört root (Kubernetes fsGroup): Dateien selbst sind trotzdem 0600
    return path


def _key(key_id: str | None = None) -> tuple[str, bytes]:
    keys = parse_keys(settings.TACHYON_ENCRYPTION_KEYS)
    kid = key_id or next(iter(keys))
    if kid not in keys:
        raise BackupError(_("Schlüssel %(kid)s fehlt in TACHYON_ENCRYPTION_KEYS, Backup nicht lesbar") % {"kid": kid})
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"tachyon backup v1").derive(keys[kid])
    return kid, derived


def _pg_env() -> dict:
    db = settings.DATABASES["default"]
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "PGHOST": str(db.get("HOST") or ""),
        "PGPORT": str(db.get("PORT") or "5432"),
        "PGUSER": str(db.get("USER") or ""),
        "PGPASSWORD": str(db.get("PASSWORD") or ""),
        "PGSSLMODE": str((db.get("OPTIONS") or {}).get("sslmode", "prefer")),
    }
    return env


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise BackupError(_("%(name)s nicht gefunden, bitte postgresql-client installieren") % {"name": name})
    return found


def _run(cmd: list[str]) -> None:
    try:
        proc = subprocess.run(  # noqa: S603 (feste Argumente, keine Shell)
            cmd, env=_pg_env(), capture_output=True, text=True, timeout=DUMP_TIMEOUT
        )
    except subprocess.TimeoutExpired as exc:
        raise BackupError(_("Zeitüberschreitung bei %(name)s") % {"name": Path(cmd[0]).name}) from exc
    if proc.returncode != 0:
        lines = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()]
        raise BackupError(_("%(name)s fehlgeschlagen: ") % {"name": Path(cmd[0]).name} + " ".join(lines[-3:])[-400:])


def _new_name(directory: Path) -> str:
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    name = f"tachyon-{stamp}.tbk"
    n = 1
    while (directory / name).exists():
        name = f"tachyon-{stamp}-{n}.tbk"
        n += 1
    return name


def create(reason: str, user: str | None = None) -> BackupInfo:
    directory = backup_dir()
    db = settings.DATABASES["default"]
    with tempfile.TemporaryDirectory(prefix="tachyon-backup-") as tmp:
        dump = Path(tmp) / "db.dump"
        _run([_tool("pg_dump"), "--format=custom", "--no-owner", "--no-privileges", "-f", str(dump), db["NAME"]])
        plain = dump.read_bytes()
    key_id, key = _key()
    header = json.dumps(
        {
            "created_at": timezone.now().isoformat(),
            "reason": reason,
            "created_by": user or "",
            "version": APP_VERSION,
            "key_id": key_id,
        },
        sort_keys=True,
    ).encode()
    nonce = os.urandom(NONCE_BYTES)
    blob = MAGIC + header + b"\n" + nonce + AESGCM(key).encrypt(nonce, plain, MAGIC + header)
    name = _new_name(directory)
    tmp_path = directory / (name + ".part")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(blob)
        fh.flush()
        os.fsync(fh.fileno())
    tmp_path.rename(directory / name)
    rotate()
    from backups.models import BackupStatus

    BackupStatus.objects.update_or_create(
        pk=1, defaults={"last_ok_at": timezone.now(), "last_error": "", "alerted_at": None}
    )
    return get(name)


def _read_header(path: Path) -> tuple[dict, bytes, int]:
    with path.open("rb") as fh:
        head = fh.read(len(MAGIC) + MAX_HEADER)
    if not head.startswith(MAGIC):
        raise BackupError(_("Keine Tachyon-Backup-Datei"))
    rest = head[len(MAGIC) :]
    end = rest.find(b"\n")
    if end < 0:
        raise BackupError(_("Backup-Kopf ungültig"))
    raw = rest[:end]
    try:
        meta = json.loads(raw)
    except ValueError as exc:
        raise BackupError(_("Backup-Kopf ungültig")) from exc
    return meta, raw, len(MAGIC) + end + 1


def get(name: str) -> BackupInfo:
    if not NAME_RE.fullmatch(name or ""):
        raise BackupError(_("Ungültiger Backup-Name"))
    path = backup_dir() / name
    if path.is_symlink() or not path.is_file():
        raise BackupError(_("Backup nicht gefunden"))
    meta, _off, _hdr = _read_header(path)
    try:
        created = datetime.fromisoformat(meta["created_at"])
    except (KeyError, ValueError) as exc:
        raise BackupError(_("Backup-Kopf ungültig")) from exc
    return BackupInfo(
        name=name,
        path=path,
        size=path.stat().st_size,
        created_at=created,
        reason=str(meta.get("reason", "")),
        created_by=str(meta.get("created_by", "")),
        version=str(meta.get("version", "")),
        key_id=str(meta.get("key_id", "")),
    )


def due(now: datetime | None = None) -> bool:
    """Ist das tägliche Backup fällig? Ab der eingestellten Uhrzeit, wenn heute seither keines automatisch lief.
    Prüft alle 15 Minuten (Celery Beat oder CronJob), deshalb gilt eine neue Uhrzeit ohne Neustart"""
    from systemconfig import runtime

    now = timezone.localtime(now or timezone.now())
    hour, minute = (int(p) for p in runtime.get().backup_time.split(":"))
    slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < slot:
        return False
    return not any(b.reason == "automatisch" and b.created_at >= slot for b in list_backups())


def list_backups() -> list[BackupInfo]:
    out = []
    for path in backup_dir().iterdir():
        if not NAME_RE.fullmatch(path.name):
            continue
        try:
            out.append(get(path.name))
        except BackupError:
            continue
    return sorted(out, key=lambda b: (b.created_at, b.name), reverse=True)


def rotate(keep: int | None = None) -> list[str]:
    keep = keep or runtime.get().backup_keep
    removed = []
    for info in list_backups()[keep:]:
        info.path.unlink(missing_ok=True)
        removed.append(info.name)
    return removed


def delete(name: str) -> None:
    get(name).path.unlink()


def decrypt_to(info: BackupInfo, dest: Path) -> None:
    meta, raw, offset = _read_header(info.path)
    _kid, key = _key(meta.get("key_id"))
    data = info.path.read_bytes()[offset:]
    try:
        plain = AESGCM(key).decrypt(data[:NONCE_BYTES], data[NONCE_BYTES:], MAGIC + raw)
    except (InvalidTag, ValueError) as exc:
        raise BackupError(_("Backup beschädigt oder mit anderem Schlüssel erstellt")) from exc
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(plain)


def from_file(path: Path) -> BackupInfo:
    """Backup-Datei ausserhalb des Backup-Ordners, z. B. von einem anderen Server kopiert"""
    if not path.is_file():
        raise BackupError(_("Backup nicht gefunden"))
    meta, _raw, _offset = _read_header(path)
    try:
        created = datetime.fromisoformat(meta["created_at"])
    except (KeyError, ValueError) as exc:
        raise BackupError(_("Backup-Kopf ungültig")) from exc
    return BackupInfo(
        name=path.name, path=path, size=path.stat().st_size, created_at=created, reason=str(meta.get("reason", "")),
        created_by=str(meta.get("created_by", "")), version=str(meta.get("version", "")),
        key_id=str(meta.get("key_id", "")),
    )  # fmt: skip


# Alles im Schema public entfernen, auch Tabellen, die das Backup noch nicht kennt. «pg_restore --clean» löscht nur,
# was im Backup steht: nach dem Einspielen eines älteren Standes blieben neue Tabellen stehen, und die Migrationen
# danach scheiterten daran. Läuft in derselben Transaktion wie das Einspielen
CLEAR_SQL = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT viewname FROM pg_views WHERE schemaname = 'public' LOOP
    EXECUTE format('DROP VIEW IF EXISTS public.%I CASCADE', r.viewname);
  END LOOP;
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('DROP TABLE IF EXISTS public.%I CASCADE', r.tablename);
  END LOOP;
  FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP
    EXECUTE format('DROP SEQUENCE IF EXISTS public.%I CASCADE', r.sequencename);
  END LOOP;
  FOR r IN SELECT p.oid::regprocedure AS sig FROM pg_proc p
           WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f'
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e') LOOP
    EXECUTE format('DROP FUNCTION IF EXISTS %s CASCADE', r.sig);
  END LOOP;
END $$;
"""


def restore(info: BackupInfo, *, database: str | None = None, safety_backup: bool = True, user: str = "") -> None:
    """Spielt ein Backup ein. Vorher wird der aktuelle Stand gesichert (Sicherheits-Backup), danach laufen die
    Migrationen, damit auch ein Backup einer älteren Version zur laufenden passt"""
    with tempfile.TemporaryDirectory(prefix="tachyon-restore-") as tmp:
        dump, clear, script = (Path(tmp) / n for n in ("db.dump", "clear.sql", "restore.sql"))
        decrypt_to(info, dump)  # zuerst prüfen: ein beschädigtes Backup ändert nichts
        clear.write_text(CLEAR_SQL, encoding="utf-8")
        _run([_tool("pg_restore"), "--no-owner", "--no-privileges", "-f", str(script), str(dump)])
        if safety_backup:
            create(f"vor Wiederherstellung von {info.name}", user=user)
        target = database or settings.DATABASES["default"]["NAME"]
        _run(
            [
                _tool("psql"), "--no-psqlrc", "--quiet", "--single-transaction", "-v", "ON_ERROR_STOP=1",
                "-d", target, "-f", str(clear), "-f", str(script),
            ]
        )  # fmt: skip
    if database is None:
        from django.core.management import call_command
        from django.db import connection

        connection.close()  # alte Verbindung kennt noch die vorherigen Tabellen
        call_command("migrate", interactive=False, verbosity=0)
