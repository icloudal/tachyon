from celery import shared_task
from django.conf import settings

from backups import offsite


@shared_task(name="backups.scheduled")
def scheduled_backup() -> str:
    if settings.TACHYON_BACKUP_CRONJOB:
        return ""
    info = offsite.tick()
    return info.name if info else ""
