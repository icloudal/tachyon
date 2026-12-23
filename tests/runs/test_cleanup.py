"""Aufbewahrung von Jobs und Output"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from runs.cleanup import cleanup
from runs.models import Run, RunLine

from .conftest import PW
from .test_views import make_run, tpl  # noqa: F401

pytestmark = pytest.mark.django_db


def aged(tpl, days, **kw):  # noqa: F811
    run = make_run(tpl, status=kw.pop("status", Run.Status.SUCCESS))
    when = timezone.now() - timedelta(days=days)
    Run.objects.filter(pk=run.pk).update(created_at=when, finished_at=when, timeline=[[1, 1.0]], **kw)
    return run


def test_nothing_is_deleted_by_default(tpl):  # noqa: F811
    aged(tpl, 3000)
    aged(tpl, 2999)
    assert cleanup() == {"outputs": 0, "jobs": 0}
    assert RunLine.objects.count() == 6


def test_output_only(tpl, settings, client):  # noqa: F811
    settings.TACHYON_OUTPUT_KEEP_DAYS = 30
    old, new = aged(tpl, 31), aged(tpl, 29)
    running = make_run(tpl)
    Run.objects.filter(pk=running.pk).update(created_at=timezone.now() - timedelta(days=90))
    assert cleanup() == {"outputs": 1, "jobs": 0}
    assert set(RunLine.objects.values_list("run_id", flat=True)) == {new.pk, running.pk}
    old.refresh_from_db()
    assert old.output_deleted and old.line_count == 0 and old.timeline == [] and old.status == "success"
    assert AuditEvent.objects.get(action="run.cleanup").data == {"outputs": 1, "jobs": 0}
    assert cleanup() == {"outputs": 0, "jobs": 0}  # nicht noch einmal gezählt
    client.login(username="owner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", old.pk])).content.decode()
    assert "Aufbewahrungsfrist" in html and "data-live" not in html


def test_jobs_keep_latest_per_template_and_mode(tpl, settings):  # noqa: F811
    settings.TACHYON_JOB_KEEP_DAYS = 30
    aged(tpl, 60)
    last_apply = aged(tpl, 50)
    last_check = aged(tpl, 55, mode="check")
    fresh_other = aged(tpl, 200, template=None)
    assert cleanup()["jobs"] == 2
    assert set(Run.objects.values_list("pk", flat=True)) == {last_apply.pk, last_check.pk}
    assert not Run.objects.filter(pk=fresh_other.pk).exists()


def test_jobs_of_open_workflow_stay(tpl, settings):  # noqa: F811
    from workflows.models import StepRun, WorkflowRun

    settings.TACHYON_JOB_KEEP_DAYS = 1
    run = aged(tpl, 5)
    aged(tpl, 4)
    wrun = WorkflowRun.objects.create(project=tpl.project, workflow_name="W")
    StepRun.objects.create(wrun=wrun, position=1, kind="template", name="a", run=run)
    assert cleanup()["jobs"] == 0
    WorkflowRun.objects.filter(pk=wrun.pk).update(finished_at=timezone.now())
    assert cleanup()["jobs"] == 1


@pytest.mark.parametrize("value", ["-1", "4000", "x"])
def test_invalid_days(value):
    from django.core.exceptions import ImproperlyConfigured

    from tachyon.config import _keep_days

    with pytest.raises(ImproperlyConfigured):
        _keep_days({"TACHYON_JOB_KEEP_DAYS": value}, "TACHYON_JOB_KEEP_DAYS")


def test_timeline_and_task_seconds(tpl, client, monkeypatch):  # noqa: F811
    from runs import executors

    run = make_run(tpl, n=0)
    now = [1000.0]
    monkeypatch.setattr(executors.time, "time", lambda: now[0])
    sink = executors.LineSink(run)
    for text, step in (
        ("PLAY [a] ***", 1),
        ("TASK [x] ***", 2.5),
        ("ok: [h]", 0),
        ("TASK [y] ***", 4),
        ("PLAY RECAP **", 0),
    ):
        sink.add(text)
        now[0] += step
    sink.close()
    run.refresh_from_db()
    assert run.timeline == [[1, 1000.0], [2, 1001.0], [4, 1003.5], [5, 1007.5]]
    assert run.task_seconds() == {1: 1.0, 2: 2.5, 4: 4.0}
    client.login(username="owner", password=PW)
    data = client.get(reverse("runs:tasks", args=["web", run.pk])).json()
    assert data["tasks"] == {"1": 1.0, "2": 2.5, "4": 4.0} and data["running"] >= 0
    client.logout()
    assert client.get(reverse("runs:tasks", args=["web", run.pk])).status_code == 302
