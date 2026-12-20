from celery import shared_task
from django.db import transaction
from django.utils import timezone

from audit.record import record
from runs.executors import finalize, get_executor
from runs.models import Run


def execute_run(run_id: int) -> str:
    with transaction.atomic():
        run = Run.objects.select_for_update(of=("self",)).select_related("template").get(pk=run_id)
        if run.status != Run.Status.QUEUED:
            return run.status
        if blocking_run(run, lock=True):
            transaction.on_commit(lambda: _retry_later(run.pk))
            return Run.Status.QUEUED
        # Ohne Template (gelöscht) nicht starten; Ad-hoc-Jobs haben absichtlich keins
        if run.cancel_requested or (run.template is None and not run.adhoc):
            Run.objects.filter(pk=run.pk).update(status=Run.Status.CANCELED, finished_at=timezone.now())
            canceled = True
        else:
            canceled = False
            Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING, started_at=timezone.now())
    if canceled:
        run.refresh_from_db()
        _workflow_next(run)
        return Run.Status.CANCELED
    run.refresh_from_db()
    from notifications.tasks import queue_run_started

    queue_run_started(run)
    try:
        state = get_executor().execute(run)
    except Exception as exc:  # noqa: BLE001 (jeder Fehler muss den Lauf sauber beenden)
        state = {"error": f"{type(exc).__name__}: {exc}"[:2000]}
    run = finalize(run, state)
    record(
        "run.finish",
        project=run.project,
        target=str(run.pk),
        data={"status": run.status, "exit": run.exit_code, "template": run.template_name},
    )
    from notifications.tasks import queue_run_finished

    queue_run_finished(run)
    _workflow_next(run)
    return run.status


def _workflow_next(run: Run) -> None:
    """Gehört der Job zu einem Workflow, den nächsten Schritt starten"""
    from workflows.engine import run_finished

    run_finished(run)


RETRY_SECONDS = 15


def blocking_run(run: Run, lock: bool = False):
    """Laufender Job desselben Templates, wenn gleichzeitige Jobs nicht erlaubt sind"""
    from playbooks.models import Template

    if run.template_id is None or run.template is None or run.template.allow_concurrent or run.adhoc:
        return None
    if lock:
        # Template sperren: zwei wartende Jobs dürfen nicht gleichzeitig loslaufen
        Template.objects.select_for_update().filter(pk=run.template_id).first()
    return (
        Run.objects.filter(template_id=run.template_id, status=Run.Status.RUNNING)
        .exclude(pk=run.pk)
        .order_by("pk")
        .first()
    )


def _retry_later(run_id: int) -> None:
    execute_run_task.apply_async((run_id,), countdown=RETRY_SECONDS)


@shared_task(name="tachyon.execute_run", acks_late=True)
def execute_run_task(run_id: int) -> str:
    return execute_run(run_id)
