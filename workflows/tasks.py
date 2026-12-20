from celery import shared_task

from .engine import expire_approvals


@shared_task(name="workflows.expire", ignore_result=True)
def expire_task() -> int:
    return expire_approvals()
