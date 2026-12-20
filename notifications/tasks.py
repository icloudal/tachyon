from celery import shared_task

from notifications.service import notify_run
from runs.models import Run


@shared_task(name="notifications.run_finished", ignore_result=True)
def run_finished(run_id: int) -> int:
    run = Run.objects.select_related("project", "created_by").filter(pk=run_id).first()
    return notify_run(run) if run else 0


def queue_run_finished(run: Run) -> None:
    """Versand im Hintergrund, Fehler beim Einreihen dürfen den Job nicht beeinflussen"""
    try:
        run_finished.delay(run.pk)
    except Exception:  # noqa: BLE001, S110
        import logging

        logging.getLogger(__name__).warning("Benachrichtigung für Job %s nicht eingereiht", run.pk, exc_info=True)


@shared_task(name="notifications.run_started", ignore_result=True)
def run_started(run_id: int) -> int:
    from notifications.service import notify_started

    run = Run.objects.select_related("project", "created_by").filter(pk=run_id).first()
    return notify_started(run) if run else 0


@shared_task(name="notifications.approval", ignore_result=True)
def approval(step_id: int) -> int:
    from notifications.service import notify_approval
    from workflows.models import StepRun

    step = StepRun.objects.select_related("wrun__project").filter(pk=step_id).first()
    return notify_approval(step) if step else 0


def _queue(task, pk: int, what: str) -> None:
    try:
        task.delay(pk)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("Benachrichtigung (%s %s) nicht eingereiht", what, pk, exc_info=True)


def queue_run_started(run: Run) -> None:
    """Nur einreihen, wenn ein Kanal das Ereignis will: spart bei vielen Jobs Aufgaben im Broker"""
    from notifications.models import Channel

    if Channel.objects.filter(project_id=run.project_id, enabled=True, on_start=True).exists():
        _queue(run_started, run.pk, "start")


def queue_approval(step) -> None:
    from notifications.models import Channel

    if Channel.objects.filter(project_id=step.wrun.project_id, enabled=True, on_approval=True).exists():
        _queue(approval, step.pk, "approval")
