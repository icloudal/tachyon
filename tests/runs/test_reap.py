"""Lost jobs: worker crashed or queue emptied"""

from contextlib import nullcontext
from datetime import timedelta

import pytest
from django.utils import timezone

from runs import tasks
from runs.executors import Heartbeat
from runs.models import Run

from .test_views import make_run, tpl  # noqa: F401

pytestmark = pytest.mark.django_db


def age(run, **fields):
    Run.objects.filter(pk=run.pk).update(**{k: timezone.now() - timedelta(seconds=v) for k, v in fields.items()})


def test_running_without_heartbeat_ends_as_error_and_unblocks(tpl):  # noqa: F811
    tpl.allow_concurrent = False
    tpl.save()
    dead, alive, old = make_run(tpl), make_run(tpl), make_run(tpl)
    age(dead, started_at=4000, heartbeat_at=600)
    age(alive, started_at=4000, heartbeat_at=20)
    age(old, started_at=4000)  # started before the update: no heartbeat yet
    assert tasks.reap()["lost"] == 2
    for run, status in ((dead, Run.Status.ERROR), (alive, Run.Status.RUNNING), (old, Run.Status.ERROR)):
        run.refresh_from_db()
        assert run.status == status
    assert "worker" in dead.error and dead.finished_at
    assert tasks.reap()["lost"] == 0


def test_queued_job_missing_in_queue_is_queued_again_once(tpl, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(tasks.execute_run_task, "delay", sent.append)
    monkeypatch.setattr(tasks, "_queue_length", lambda: 0)
    old, fresh = make_run(tpl, status=Run.Status.QUEUED), make_run(tpl, status=Run.Status.QUEUED)
    age(old, created_at=900)
    tasks.reap()
    tasks.reap()
    assert sent == [old.pk]
    assert fresh.pk not in sent


@pytest.mark.parametrize("length", [5, -1])
def test_full_or_unknown_queue_is_left_alone(tpl, monkeypatch, length):  # noqa: F811
    sent = []
    monkeypatch.setattr(tasks.execute_run_task, "delay", sent.append)
    monkeypatch.setattr(tasks, "_queue_length", lambda: length)
    age(make_run(tpl, status=Run.Status.QUEUED), created_at=900)
    tasks.reap()
    assert sent == []


def test_empty_queue_is_not_unknown(monkeypatch):
    """Redis has no key for an empty queue and reports it as missing. Lost jobs were then never queued again"""
    from types import SimpleNamespace

    from amqp.exceptions import ChannelError
    from celery import current_app

    def fails_with(error):
        def declare(*args, **kwargs):
            raise error

        conn = SimpleNamespace(default_channel=SimpleNamespace(queue_declare=declare))
        monkeypatch.setattr(current_app, "connection_for_read", lambda: nullcontext(conn))

    fails_with(ChannelError("NOT_FOUND - no queue"))
    assert tasks._queue_length() == 0
    fails_with(ConnectionError("Redis unreachable"))
    assert tasks._queue_length() == -1


def test_heartbeat_writes_rarely(tpl, django_assert_num_queries):  # noqa: F811
    run = make_run(tpl)
    hb = Heartbeat(run)
    with django_assert_num_queries(1):
        for _ in range(50):
            hb.beat()
    run.refresh_from_db()
    assert run.heartbeat_at


def test_many_hosts_problems_first_and_limited(tpl):  # noqa: F811
    from hosts.models import HostResult

    run = make_run(tpl, status=Run.Status.SUCCESS)
    HostResult.objects.bulk_create(
        HostResult(run=run, project=tpl.project, host=f"h{i:04d}", state="failed" if i == 599 else "ok", mode="run")
        for i in range(600)
    )
    page = run.host_page()
    assert page["total"] == 600 and len(page["rows"]) == 500 and page["rows"][0].host == "h0599"


def test_stop_works_when_the_worker_is_gone(project):
    from datetime import timedelta

    from django.utils import timezone

    from runs import tasks
    from runs.models import Run

    run = Run.objects.create(
        project=project, template_name="T", mode="run", status="running", started_at=timezone.now()
    )
    Run.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now(), cancel_requested=True)
    assert tasks.stop_without_worker(run.pk) is False  # the worker is alive and ends the job itself
    Run.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now() - timedelta(seconds=60))
    tasks.reap()
    run.refresh_from_db()
    assert run.status == "canceled" and run.finished_at
