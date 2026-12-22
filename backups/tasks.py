import logging

from celery import shared_task

from audit.record import record
from backups import service

log = logging.getLogger(__name__)


@shared_task(name="backups.scheduled")
def scheduled_backup() -> str:
    from systemconfig.runtime import get

    if not get().beat_backup or not service.due():
        return ""
    info = service.create("automatisch", user="")
    record("backup.created", actor=None, target=info.name, data={"reason": "automatisch", "size": info.size})
    log.info("Automatisches Backup %s erstellt", info.name)
    return info.name
