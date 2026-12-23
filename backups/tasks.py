from celery import shared_task

from backups import offsite


@shared_task(name="backups.scheduled")
def scheduled_backup() -> str:
    info = offsite.tick()
    return info.name if info else ""
