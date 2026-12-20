"""Pro Template: gleichzeitige Läufe erlauben oder warten lassen"""

import pytest
from django.urls import reverse

from runs import tasks
from runs.models import Run

from .conftest import PW
from .test_views import runner_user, tpl  # noqa: F401


@pytest.fixture
def ran(monkeypatch):
    calls, retries = [], []
    monkeypatch.setattr(
        tasks,
        "get_executor",
        lambda: type("E", (), {"execute": lambda self, run: calls.append(run.pk) or {"exit": 0}})(),
    )
    monkeypatch.setattr(tasks, "_retry_later", lambda run_id: retries.append(run_id))
    monkeypatch.setattr("notifications.tasks.queue_run_finished", lambda run: None)
    monkeypatch.setattr("notifications.tasks.queue_run_started", lambda run: None)
    return calls, retries


def _run(tpl, status="queued"):  # noqa: F811
    return Run.objects.create(project=tpl.project, template=tpl, template_name="T", mode="run", status=status)


def test_waits_while_other_run_active(tpl, ran, django_capture_on_commit_callbacks):  # noqa: F811
    calls, retries = ran
    tpl.allow_concurrent = False
    tpl.save()
    busy = _run(tpl, "running")
    waiting = _run(tpl)
    with django_capture_on_commit_callbacks(execute=True):
        assert tasks.execute_run(waiting.pk) == "queued"
    waiting.refresh_from_db()
    assert waiting.status == "queued" and calls == [] and retries == [waiting.pk]
    Run.objects.filter(pk=busy.pk).update(status="success")
    assert tasks.execute_run(waiting.pk) == "success" and calls == [waiting.pk]


def test_concurrent_allowed_by_default(tpl, ran):  # noqa: F811
    calls, retries = ran
    _run(tpl, "running")
    second = _run(tpl)
    assert tasks.execute_run(second.pk) == "success" and retries == []


def test_detail_shows_waiting_hint(client, tpl, runner_user):  # noqa: F811
    tpl.allow_concurrent = False
    tpl.save()
    busy = _run(tpl, "running")
    waiting = _run(tpl)
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", waiting.pk])).content.decode()
    assert f"Wartet, bis Job #{busy.pk} fertig ist" in html
