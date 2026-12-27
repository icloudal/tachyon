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
        # Do not start without a template (deleted); ad hoc jobs deliberately have none
        if run.cancel_requested or (run.template is None and not run.adhoc):
            Run.objects.filter(pk=run.pk).update(status=Run.Status.CANCELED, finished_at=timezone.now())
            canceled = True
        elif reason := _blocked_by_window(run):
            # Still allowed when queued, blocked in the meantime (e.g. waited long for another job)
            Run.objects.filter(pk=run.pk).update(
                status=Run.Status.CANCELED, finished_at=timezone.now(), error=reason[:2000]
            )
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
    from django.utils import translation

    from runs.spec import run_language

    try:
        with translation.override(run_language(run)):
            state = get_executor().execute(run)
    except Exception as exc:  # noqa: BLE001 (every error must end the run cleanly)
        state = {"error": f"{type(exc).__name__}: {exc}"[:2000]}
    return _finish(run, state)


def _blocked_by_window(run: Run) -> str:
    from django.utils.translation import override

    from runs.spec import run_language
    from schedules import windows

    with override(run_language(run)):
        return windows.blocked(run.project_id, run.inventory, run.mode)


def stop_without_worker(run_id: int) -> bool:
    """The worker is no longer alive and cannot see the cancellation: end the job here"""
    from datetime import timedelta

    old = timezone.now() - timedelta(seconds=STOP_SECONDS)
    with transaction.atomic():
        run = Run.objects.select_for_update(of=("self",)).get(pk=run_id)
        if run.status != Run.Status.RUNNING or (run.heartbeat_at or run.started_at or timezone.now()) > old:
            return False
        _delete_pod(run)
        _finish(run, {"canceled": True})
    return True


def _finish(run: Run, state: dict) -> str:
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
    """If the job belongs to a workflow, start the next step"""
    from workflows.engine import run_finished

    run_finished(run)


LOST_SECONDS = 180
# This long without a heartbeat, then "Stop" works without the worker: otherwise it reports every 15 seconds
STOP_SECONDS = 45
QUEUE_LOST_SECONDS = 300


def reap() -> dict:
    """Clean up lost jobs, every minute (Celery Beat):

    - "Running" without a heartbeat: the worker crashed or was killed. The job ends as an error, otherwise it would
      stay forever and block templates without simultaneous jobs
    - "Queued" but no longer in the queue (e.g. Redis restarted without storage): queue it again"""
    from datetime import timedelta

    from django.core.cache import cache
    from django.db.models.functions import Coalesce
    from django.utils.translation import gettext, override

    from runs.spec import run_language

    now = timezone.now()
    for pk in Run.objects.filter(status=Run.Status.RUNNING, cancel_requested=True).values_list("pk", flat=True)[:100]:
        stop_without_worker(pk)
    lost = list(
        Run.objects.filter(status=Run.Status.RUNNING)
        .annotate(seen=Coalesce("heartbeat_at", "started_at"))
        .filter(seen__lt=now - timedelta(seconds=LOST_SECONDS))
        .values_list("pk", flat=True)[:100]
    )
    for pk in lost:
        run = Run.objects.select_related("project", "created_by").get(pk=pk)
        with override(run_language(run)):
            message = gettext("The worker stopped during the job. Please check the state of the hosts")
        _delete_pod(run)
        _finish(run, {"error": message})
    requeued = 0
    waiting = Run.objects.filter(status=Run.Status.QUEUED, created_at__lt=now - timedelta(seconds=QUEUE_LOST_SECONDS))
    if waiting.exists() and _queue_length() == 0:
        for run in waiting.select_related("template")[:200]:
            if blocking_run(run) is None and cache.add(f"run-requeue:{run.pk}", 1, 900):
                execute_run_task.delay(run.pk)
                requeued += 1
    return {"lost": len(lost), "requeued": requeued}


def _queue_length() -> int:
    """Waiting jobs in the queue; -1 if it cannot be queried"""
    from amqp.exceptions import ChannelError
    from celery import current_app
    from django.conf import settings

    try:
        with current_app.connection_for_read() as conn:
            return conn.default_channel.queue_declare(settings.JOB_QUEUE, passive=True).message_count
    except ChannelError:
        return 0  # Redis has no key for an empty queue
    except Exception:  # noqa: BLE001 (Redis unreachable)
        return -1


def _delete_pod(run: Run) -> None:
    """In Kubernetes the pod keeps running without the worker: end it, so that nothing goes on unwatched"""
    from django.conf import settings

    if getattr(settings, "TACHYON_EXECUTOR", "local") != "kubernetes":
        return
    try:
        get_executor().delete(run)
    except Exception:  # noqa: BLE001, S110 (API unreachable: the pod ends at the time limit at the latest)
        pass


@shared_task(name="runs.cleanup")
def cleanup_task() -> dict:
    from runs.cleanup import cleanup

    return cleanup()


@shared_task(name="runs.reap")
def reap_task() -> dict:
    return reap()


RETRY_SECONDS = 15


def blocking_run(run: Run, lock: bool = False):
    """Running job of the same template if simultaneous jobs are not allowed"""
    from playbooks.models import Template

    if run.template_id is None or run.template is None or run.template.allow_concurrent or run.adhoc:
        return None
    if lock:
        # Lock the template: two waiting jobs must not start at the same time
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
