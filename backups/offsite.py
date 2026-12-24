"""Kopien an die Backup-Ziele und der regelmässige Ablauf: Backup erstellen, kopieren, bei Fehlern melden"""

import logging
import os
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from audit.record import record
from backups import remote, service
from backups.models import BackupStatus, BackupTarget

log = logging.getLogger(__name__)
RETRY = timedelta(minutes=10)
REMIND = timedelta(hours=24)


def _alert(row, title, text: str) -> None:
    """Meldet beim ersten Fehler und danach höchstens einmal am Tag"""
    now = timezone.now()
    if row.alerted_at and now - row.alerted_at < REMIND:
        return
    from notifications.service import notify_backup

    type(row).objects.filter(pk=row.pk).update(alerted_at=now)
    notify_backup(title, text)


def expired(names: list[str], keep: int, months: int) -> list[str]:
    """Was am Ziel gelöscht wird: alles ausser den letzten «keep» Backups und dem letzten jedes der letzten «months»
    Monate. Das Datum steht im Namen. keep=0: nie löschen"""
    if not keep:
        return []
    names = sorted(names, reverse=True)
    last_of_month: dict[str, str] = {}
    for name in names:
        last_of_month.setdefault(name[8:14], name)
    stay = {*names[:keep], *list(last_of_month.values())[:months]}
    return [n for n in names if n not in stay]


def copy(t: BackupTarget, info: service.BackupInfo) -> bool:
    """Kopiert ein Backup an ein Ziel, prüft die Grösse und löscht dort die ältesten"""
    BackupTarget.objects.filter(pk=t.pk).update(last_try_at=timezone.now())
    note, stored = "", None
    try:
        with remote.connect(t) as client:
            client.put(info.path, info.name)
            if client.size(info.name) != info.size:
                raise remote.TargetError(_("Die Datei kam unvollständig an"))
            try:
                names = list(remote.backups_on(client))
                stored = len(names)
                for name in expired(names, t.keep, t.keep_months):
                    client.delete(name)
                    stored -= 1
                remote.remove_leftovers(client, info.name)
            except Exception as exc:  # noqa: BLE001 (die Kopie selbst ist da)
                log.warning("Backup target %s: old backups not deleted: %s", t.name, exc)
                note = _("Löschen ist am Ziel nicht erlaubt, alte Backups bleiben dort liegen")
    except remote.TargetError as exc:
        error = str(exc)[:500]
        BackupTarget.objects.filter(pk=t.pk).update(last_error=error)
        log.warning("Backup target %s: copy of %s failed: %s", t.name, info.name, error)
        record("backup.copy_failed", target=t.name, data={"backup": info.name, "error": error})
        _alert(t, lambda: _("Backup nicht auf «%(name)s» kopiert") % {"name": t.name}, error)
        return False
    BackupTarget.objects.filter(pk=t.pk).update(
        last_error="",
        last_note=note,
        last_ok_at=timezone.now(),
        last_backup=info.name,
        alerted_at=None,
        stored=stored,
        skipped="",
    )
    record("backup.copied", target=t.name, data={"backup": info.name, "size": info.size})
    return True


def copy_all(info: service.BackupInfo, only: set[str] | None = None) -> list[tuple[BackupTarget, bool]]:
    """An alle aktiven Ziele, oder nur an die gewählten (only: IDs). Die anderen bekommen erst das nächste Backup"""
    targets = BackupTarget.objects.filter(enabled=True)
    if only is not None:
        left_out = [t.pk for t in targets if str(t.pk) not in only]
        BackupTarget.objects.filter(pk__in=left_out).update(skipped=info.name)
        targets = [t for t in targets if t.pk not in left_out]
    return [(t, copy(t, info)) for t in targets]


def catch_up() -> None:
    """Fehlt am Ziel das neuste Backup (Ziel neu oder war nicht erreichbar), wird es nachgeholt"""
    backups = service.list_backups()
    if not backups:
        return
    late = Q(last_try_at=None) | Q(last_try_at__lt=timezone.now() - RETRY)
    for t in BackupTarget.objects.filter(late, enabled=True, last_backup__lt=backups[0].name).exclude(
        skipped=backups[0].name
    ):
        copy(t, backups[0])


def tick() -> service.BackupInfo | None:
    """Alle 15 Minuten (Celery Beat oder CronJob): fälliges Backup erstellen, dann Kopien nachholen"""
    from systemconfig.runtime import get

    info = None
    if get().beat_backup and service.due():
        try:
            info = service.create("automatisch", user="")
        except Exception as exc:
            status = BackupStatus.load()
            BackupStatus.objects.filter(pk=1).update(last_error=str(exc)[:500])
            _alert(status, lambda: _("Automatisches Backup fehlgeschlagen"), str(exc)[:500])
            raise
        record("backup.created", target=info.name, data={"reason": "automatisch", "size": info.size})
        log.info("Automatic backup %s created", info.name)
        copy_all(info)
    catch_up()
    return info


def fetch(t: BackupTarget, name: str) -> service.BackupInfo:
    """Holt ein Backup vom Ziel in den Backup-Ordner, danach lässt es sich wie jedes andere wiederherstellen"""
    if not service.NAME_RE.fullmatch(name):
        raise service.BackupError(_("Ungültiger Backup-Name"))
    dest = service.backup_dir() / name
    if dest.exists():
        return service.get(name)
    part = dest.with_name(f"{name}.{os.getpid()}.part")
    os.close(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    try:
        with remote.connect(t) as client:
            client.get(name, part)
        service.from_file(part)  # nur echte Backup-Dateien übernehmen
        part.rename(dest)
    except remote.TargetError as exc:
        raise service.BackupError(str(exc)) from exc
    finally:
        part.unlink(missing_ok=True)
    return service.get(name)
