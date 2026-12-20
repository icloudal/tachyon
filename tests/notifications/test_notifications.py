"""Benachrichtigungen per E-Mail und Microsoft Teams (Workflows-Webhook)"""

import json

import pytest
from django.core import mail
from django.urls import reverse

from audit.models import AuditEvent
from inventories.models import Inventory
from notifications import service
from notifications.models import Channel
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run

from .conftest import PW

HOOK = "https://prod-12.westeurope.logic.azure.com:443/workflows/abc/triggers/manual/paths/invoke?sig=GEHEIM123"


@pytest.fixture(autouse=True)
def smtp(settings):
    settings.EMAIL_HOST = "smtp.example.com"
    settings.TACHYON_BASE_URL = "https://tachyon.example.com"
    settings.TACHYON_NOTIFY_ALLOWED_HOSTS = ["logic.azure.com", "api.powerplatform.com"]


@pytest.fixture
def setup(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    t = Template.objects.create(project=project, name="Firewall", repository=repo, playbook="site.yml", inventory=inv)
    return u, t


def make_run(t, status="failed", mode="run", stats=None, **kw):
    return Run.objects.create(
        project=t.project,
        template=t,
        template_name=t.name,
        inventory_name="prod",
        mode=mode,
        status=status,
        stats=stats or {"w1": {"ok": 3, "failed": 1}},
        **kw,
    )


def teams(project, **kw):
    c = Channel(project=project, name=kw.pop("name", "Ops"), kind="teams", **kw)
    c.set_url(HOOK)
    c.save()
    return c


@pytest.fixture
def posted(monkeypatch):
    calls = []

    def fake(url, payload):
        calls.append((url, payload))
        return 202

    monkeypatch.setattr(service, "post_json", fake)
    return calls


def test_events():
    assert service.events_for(Run(status="failed", mode="run")) == {"failed"}
    assert service.events_for(Run(status="error", mode="run")) == {"failed"}
    assert service.events_for(Run(status="success", mode="run")) == {"success"}
    assert service.events_for(Run(status="success", mode="check", stats={"a": {"changed": 1}})) == {"success", "drift"}
    assert service.events_for(Run(status="canceled", mode="run")) == set()


def test_url_encrypted_and_not_in_audit(client, setup, project):
    u, _ = setup
    client.login(username=u.username, password=PW)
    r = client.post(
        reverse("notifications:create", args=["web"]),
        {"name": "Ops", "kind": "teams", "webhook_url": HOOK, "on_failure": "on", "language": "en", "enabled": "on"},
    )
    assert r.status_code == 302, r.content.decode()
    c = Channel.objects.get()
    assert c.reveal_url() == HOOK and b"GEHEIM123" not in bytes(c.ciphertext)
    ev = AuditEvent.objects.get(action="notification.create")
    assert "GEHEIM123" not in json.dumps(ev.data)
    html = client.get(reverse("notifications:edit", args=["web", c.pk])).content.decode()
    assert "GEHEIM123" not in html
    # Bearbeiten ohne neue URL behält die alte
    r = client.post(
        reverse("notifications:edit", args=["web", c.pk]),
        {"name": "Ops 2", "kind": "teams", "webhook_url": "", "on_drift": "on", "language": "de", "enabled": "on"},
    )
    assert r.status_code == 302
    c.refresh_from_db()
    assert c.name == "Ops 2" and c.reveal_url() == HOOK and not c.on_failure


@pytest.mark.parametrize(
    "url",
    [
        "http://prod-1.westeurope.logic.azure.com/x",
        "https://10.0.0.5/hook",
        "https://evil.example.com/logic.azure.com",
        "https://logic.azure.com.evil.example/x",
        "https://user:pw@prod-1.logic.azure.com/x",
    ],
)
def test_webhook_url_rejected(client, setup, url):
    u, _ = setup
    client.login(username=u.username, password=PW)
    r = client.post(
        reverse("notifications:create", args=["web"]),
        {"name": "x", "kind": "teams", "webhook_url": url, "on_failure": "on", "language": "de"},
    )
    assert r.status_code == 200 and not Channel.objects.exists()


def test_email_channel_validation(client, setup, settings):
    u, _ = setup
    client.login(username=u.username, password=PW)
    url = reverse("notifications:create", args=["web"])
    base = {"name": "Mail", "kind": "email", "on_failure": "on", "language": "de"}
    assert client.post(url, {**base, "recipients": "kein-mail"}).status_code == 200
    assert client.post(url, {**base, "recipients": ""}).status_code == 200
    assert client.post(url, {**base, "recipients": "a@example.com", "on_failure": ""}).status_code == 200
    r = client.post(url, {**base, "recipients": "a@example.com, b@example.com"})
    assert r.status_code == 302
    assert Channel.objects.get().recipients == "a@example.com, b@example.com"


def test_rights(client, setup, project, make_user):
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    c = teams(project)
    client.login(username="gast", password=PW)
    assert client.get(reverse("notifications:list", args=["web"])).status_code == 200
    assert client.get(reverse("notifications:create", args=["web"])).status_code == 403
    assert client.post(reverse("notifications:test", args=["web", c.pk])).status_code == 403


def test_notify_failed_run_teams(setup, project, posted):
    _, t = setup
    teams(project, language="en")
    run = make_run(t)
    assert service.notify_run(run) == 1
    url, payload = posted[0]
    assert url == HOOK and payload["type"] == "message"
    att = payload["attachments"][0]
    assert att["contentType"] == "application/vnd.microsoft.card.adaptive"
    card = att["content"]
    assert card["type"] == "AdaptiveCard"
    assert card["body"][0]["text"] == f"Tachyon: Job #{run.pk} Firewall failed"
    assert card["actions"][0]["url"] == f"https://tachyon.example.com/projekte/web/laeufe/{run.pk}/"
    assert Channel.objects.get().last_sent_at is not None


def test_drift_and_filters(setup, project, posted):
    _, t = setup
    teams(project, name="nur-fehler", on_drift=False)
    teams(project, name="drift", on_failure=False)
    teams(project, name="aus", enabled=False)
    run = make_run(t, status="success", mode="check", stats={"w1": {"changed": 2}, "w2": {"ok": 1}})
    assert service.notify_run(run) == 1
    title = posted[0][1]["attachments"][0]["content"]["body"][0]["text"]
    assert title == "Tachyon: Drift: Firewall weicht auf 1 Host ab"
    assert service.notify_run(make_run(t, status="success")) == 0
    assert service.notify_run(make_run(t, status="canceled")) == 0


def test_email_sent(setup, project):
    _, t = setup
    Channel.objects.create(project=project, name="Mail", kind="email", recipients="ops@example.com\nlead@example.com")
    run = make_run(t)
    assert service.notify_run(run) == 1
    m = mail.outbox[0]
    assert m.to == ["ops@example.com", "lead@example.com"]
    assert m.subject == f"Tachyon: Job #{run.pk} Firewall fehlgeschlagen"
    assert f"/projekte/web/laeufe/{run.pk}/" in m.body and "Hosts" in m.body


def test_send_error_is_recorded(setup, project, monkeypatch):
    _, t = setup
    teams(project)

    def boom(url, payload):
        raise service.SendError("HTTP 400")

    monkeypatch.setattr(service, "post_json", boom)
    assert service.notify_run(make_run(t)) == 0
    assert Channel.objects.get().last_error == "HTTP 400"


def test_test_button(client, setup, project, posted):
    u, _ = setup
    c = teams(project)
    client.login(username=u.username, password=PW)
    r = client.post(reverse("notifications:test", args=["web", c.pk]), follow=True)
    assert "Testnachricht" in r.content.decode()
    assert posted and AuditEvent.objects.filter(action="notification.test").exists()


def test_post_json_revalidates_url(settings):
    settings.TACHYON_NOTIFY_ALLOWED_HOSTS = ["example.org"]
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        service.post_json(HOOK, {})


def test_execute_run_queues_notification(setup, monkeypatch):
    _, t = setup
    from runs import tasks

    queued = []
    monkeypatch.setattr("notifications.tasks.queue_run_finished", lambda run: queued.append(run.pk))
    monkeypatch.setattr(tasks, "get_executor", lambda: type("E", (), {"execute": lambda self, run: {"exit": 2}})())
    run = make_run(t, status="queued")
    assert tasks.execute_run(run.pk) == "failed"
    assert queued == [run.pk]


def test_new_channel_defaults_to_user_language(client, setup):
    u, _ = setup
    client.login(username=u.username, password=PW)
    r = client.get(reverse("notifications:create", args=["web"]), HTTP_ACCEPT_LANGUAGE="fr")
    assert r.context["form"].initial["language"] == "fr"
