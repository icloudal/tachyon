"""Slack, Mattermost, eigener Webhook; Ereignisse Start und Freigabe"""

import pytest
from django.urls import reverse

from notifications import service
from notifications.models import Channel

from .conftest import PW
from .test_notifications import make_run, posted, setup, smtp  # noqa: F401

SLACK = "https://hooks.slack.com/services/T000/B000/GEHEIM"
MM = "https://chat.example.ch/hooks/abc123"
HOOK = "https://siem.example.ch/tachyon"


@pytest.fixture(autouse=True)
def allowed(smtp, settings):  # noqa: F811
    settings.TACHYON_NOTIFY_ALLOWED_HOSTS = ["hooks.slack.com", "example.ch"]


def channel(project, kind, url, **kw):
    c = Channel(project=project, name=kw.pop("name", kind), kind=kind, **kw)
    c.set_url(url)
    c.save()
    return c


def test_slack_payload(setup, project, posted):  # noqa: F811
    _, t = setup
    channel(project, "slack", SLACK, language="en")
    run = make_run(t)
    assert service.notify_run(run) == 1
    url, payload = posted[0]
    assert url == SLACK
    assert payload["text"] == f"Tachyon: Job #{run.pk} Firewall failed"
    att = payload["attachments"][0]
    assert att["color"] == "#c42b1c"
    assert att["title_link"].endswith(f"/laeufe/{run.pk}/")
    assert {"title": "Project", "value": "Web", "short": True} in att["fields"]


def test_mattermost_uses_slack_format(setup, project, posted):  # noqa: F811
    _, t = setup
    channel(project, "mattermost", MM)
    service.notify_run(make_run(t))
    assert posted[0][0] == MM and "attachments" in posted[0][1]


def test_generic_webhook_payload(setup, project, posted):  # noqa: F811
    _, t = setup
    channel(project, "webhook", HOOK)
    run = make_run(t, stats={"w1": {"ok": 2, "failed": 1}})
    service.notify_run(run)
    payload = posted[0][1]
    assert payload["source"] == "tachyon" and payload["event"] == "failed"
    assert payload["run"] == {
        "id": run.pk,
        "project": "web",
        "template": "Firewall",
        "status": "failed",
        "mode": "run",
        "hosts": {k: run.host_summary()[k] for k in ("ok", "changed", "failed", "unreachable")},
    }
    assert payload["url"].endswith(f"/laeufe/{run.pk}/")


def test_start_event(setup, project, posted, monkeypatch):  # noqa: F811
    _, t = setup
    channel(project, "slack", SLACK, name="start", on_start=True, on_failure=False)
    channel(project, "slack", SLACK, name="ohne-start")
    run = make_run(t, status="running")
    assert service.notify_started(run) == 1
    assert "started" in posted[0][1]["text"] or "gestartet" in posted[0][1]["text"]


def test_execute_run_queues_start(setup, monkeypatch):  # noqa: F811
    _, t = setup
    from runs import tasks

    started = []
    monkeypatch.setattr("notifications.tasks.queue_run_started", lambda run: started.append(run.pk))
    monkeypatch.setattr("notifications.tasks.queue_run_finished", lambda run: None)
    monkeypatch.setattr(tasks, "get_executor", lambda: type("E", (), {"execute": lambda self, run: {"exit": 0}})())
    run = make_run(t, status="queued")
    tasks.execute_run(run.pk)
    assert started == [run.pk]


def test_approval_event(setup, project, posted, django_capture_on_commit_callbacks, monkeypatch):  # noqa: F811
    from notifications import tasks
    from workflows import engine

    monkeypatch.setattr(tasks.approval, "delay", lambda pk: tasks.approval(pk))
    from workflows.models import Step, Workflow

    user, _t = setup
    channel(project, "webhook", HOOK, on_approval=True, on_failure=False)
    wf = Workflow.objects.create(project=project, name="Freigabe")
    Step.objects.create(workflow=wf, position=1, kind=Step.Kind.APPROVAL)
    with django_capture_on_commit_callbacks(execute=True):
        wrun = engine.start(wf, user)
    payload = posted[0][1]
    assert payload["event"] == "approval"
    assert payload["url"].endswith(reverse("workflows:run", args=["web", wrun.pk]))


def test_form_kinds_and_events(client, setup, project, monkeypatch):  # noqa: F811
    client.login(username="mgr", password=PW)
    url = reverse("notifications:create", args=["web"])
    r = client.post(url, {"name": "S", "kind": "slack", "webhook_url": SLACK, "on_start": "on", "language": "de"})
    assert r.status_code == 302, r.context["form"].errors
    c = Channel.objects.get(name="S")
    assert c.reveal_url() == SLACK and c.on_start and not c.recipients
    r = client.post(url, {"name": "M", "kind": "mattermost", "on_failure": "on", "language": "de"})
    assert r.status_code == 200 and "Webhook-URL angeben" in r.content.decode()
    r = client.post(
        url, {"name": "X", "kind": "webhook", "webhook_url": "https://evil.org/x", "on_failure": "on", "language": "de"}
    )
    assert r.status_code == 200 and "nicht erlaubt" in r.content.decode()
