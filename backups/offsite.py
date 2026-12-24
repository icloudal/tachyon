"""Copies to the backup targets and the regular schedule: create a backup, copy it, report errors"""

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
    """Reports the first error and after that at most once a day"""
    now = timezone.now()
    if row.alerted_at and now - row.alerted_at < REMIND:
        return
    from notifications.service import notify_backup

    type(row).objects.filter(pk=row.pk).update(alerted_at=now)
    notify_backup(title, text)


def expired(names: list[str], keep: int, months: int) -> list[str]:
    """What gets deleted at the target: everything except the last "keep" backups and the last one of each of the last
    "months" months. The date is in the name. keep=0: never delete"""
    if not keep:
        return []
    names = sorted(names, reverse=True)
    last_of_month: dict[str, str] = {}
    for name in names:
        last_of_month.setdefault(name[8:14], name)
    stay = {*names[:keep], *list(last_of_month.values())[:months]}
    return [n for n in names if n not in stay]


def copy(t: BackupTarget, info: service.BackupInfo) -> bool:
    """Copies a backup to a target, checks the size and deletes the oldest ones there"""
    BackupTarget.objects.filter(pk=t.pk).update(last_try_at=timezone.now())
    note, stored = "", None
    try:
        with remote.connect(t) as client:
            client.put(info.path, info.name)
            if client.size(info.name) != info.size:
                raise remote.TargetError(_("The file arrived incomplete"))
            try:
                names = list(remote.backups_on(client))
                stored = len(names)
                for name in expired(names, t.keep, t.keep_months):
                    client.delete(name)
                    stored -= 1
                remote.remove_leftovers(client, info.name)
            except Exception as exc:  # noqa: BLE001 (the copy itself is there)
                log.warning("Backup target %s: old backups not deleted: %s", t.name, exc)
                note = _("Deleting is not allowed at the target, old backups stay there")
    except remote.TargetError as exc:
        error = str(exc)[:500]
        BackupTarget.objects.filter(pk=t.pk).update(last_error=error)
        log.warning("Backup target %s: copy of %s failed: %s", t.name, info.name, error)
        record("backup.copy_failed", target=t.name, data={"backup": info.name, "error": error})
        _alert(t, lambda: _("Backup not copied to “%(name)s”") % {"name": t.name}, error)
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
    """To all active targets, or only to the chosen ones (only: IDs). The others get the next backup"""
    targets = BackupTarget.objects.filter(enabled=True)
    if only is not None:
        left_out = [t.pk for t in targets if str(t.pk) not in only]
        BackupTarget.objects.filter(pk__in=left_out).update(skipped=info.name)
        targets = [t for t in targets if t.pk not in left_out]
    return [(t, copy(t, info)) for t in targets]


def catch_up() -> None:
    """If the latest backup is missing at the target (new target or it was unreachable), it is copied later"""
    backups = service.list_backups()
    if not backups:
        return
    late = Q(last_try_at=None) | Q(last_try_at__lt=timezone.now() - RETRY)
    for t in BackupTarget.objects.filter(late, enabled=True, last_backup__lt=backups[0].name).exclude(
        skipped=backups[0].name
    ):
        copy(t, backups[0])


def tick() -> service.BackupInfo | None:
    """Every 15 minutes (Celery Beat or CronJob): create a due backup, then catch up on copies"""
    from systemconfig.runtime import get

    info = None
    if get().beat_backup and service.due():
        try:
            info = service.create("automatic", user="")
        except Exception as exc:
            status = BackupStatus.load()
            BackupStatus.objects.filter(pk=1).update(last_error=str(exc)[:500])
            _alert(status, lambda: _("Automatic backup failed"), str(exc)[:500])
            raise
        record("backup.created", target=info.name, data={"reason": "automatic", "size": info.size})
        log.info("Automatic backup %s created", info.name)
        copy_all(info)
    catch_up()
    return info


def fetch(t: BackupTarget, name: str) -> service.BackupInfo:
    """Fetches a backup from the target into the backup folder, after that it can be restored like any other"""
    if not service.NAME_RE.fullmatch(name):
        raise service.BackupError(_("Invalid backup name"))
    dest = service.backup_dir() / name
    if dest.exists():
        return service.get(name)
    part = dest.with_name(f"{name}.{os.getpid()}.part")
    os.close(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    try:
        with remote.connect(t) as client:
            client.get(name, part)
        service.from_file(part)  # only take real backup files
        part.rename(dest)
    except remote.TargetError as exc:
        raise service.BackupError(str(exc)) from exc
    finally:
        part.unlink(missing_ok=True)
    return service.get(name)
