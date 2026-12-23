from celery import shared_task

from inventories import known


@shared_task(name="inventories.hosts")
def refresh_hosts() -> int:
    return known.refresh()
