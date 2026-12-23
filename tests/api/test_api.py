"""REST-API: Tokens pro Benutzer, gleiche Rechte wie in der Oberfläche, nur JSON"""

import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from api.models import ApiToken
from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository
from runs.models import Run, RunLine

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def setup(db, monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda run: None)
    U = get_user_model()
    op = U.objects.create_user(username="op", password=PW)
    viewer = U.objects.create_user(username="viewer", password=PW)
    p = Project.objects.create(name="Web", slug="web")
    Project.objects.create(name="Geheim", slug="geheim")
    Membership.objects.create(project=p, user=op, role=Role.RUNNER)
    Membership.objects.create(project=p, user=viewer, role=Role.GUEST)
    repo = Repository.objects.create(project=p, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=p, name="prod", kind="static", fmt="ini", content="w1\n")
    t = Template.objects.create(project=p, name="Patch", repository=repo, playbook="site.yml", inventory=inv)
    return op, viewer, p, t


def token_for(user, **kw):
    obj, raw = ApiToken.issue(user, name="ci", **kw)
    return obj, {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


def test_token_is_hashed_and_shown_once(setup):
    op, *_ = setup
    obj, raw = ApiToken.issue(op, name="ci")
    assert raw.startswith("tch_") and len(raw) > 40
    obj.refresh_from_db()
    assert raw not in (obj.token_hash, obj.prefix)
    assert obj.prefix in raw
    assert ApiToken.authenticate(raw) == obj
    assert ApiToken.authenticate(raw + "x") is None
    assert ApiToken.authenticate("tch_nix_nix") is None
    assert ApiToken.authenticate("") is None


def test_no_or_bad_token_401(client, setup):
    url = reverse("api:projects")
    assert client.get(url).status_code == 401
    assert client.get(url, HTTP_AUTHORIZATION="Bearer falsch").status_code == 401
    r = client.get(url, HTTP_AUTHORIZATION="Basic abc")
    assert r.status_code == 401 and r["WWW-Authenticate"] == "Bearer"
    assert r.json() == {"error": "Token fehlt oder ist ungültig"}


def test_session_login_is_not_enough(client, setup):
    """Nur Tokens: eine Browser-Sitzung darf die API nicht nutzen (kein CSRF-Risiko)"""
    client.login(username="op", password=PW)
    assert client.get(reverse("api:projects")).status_code == 401


def test_expired_and_revoked(client, setup):
    op, *_ = setup
    obj, h = token_for(op, days=30)
    ApiToken.objects.filter(pk=obj.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert client.get(reverse("api:projects"), **h).status_code == 401
    obj2, h2 = token_for(op)
    obj2.revoke()
    assert client.get(reverse("api:projects"), **h2).status_code == 401


def test_inactive_user(client, setup):
    op, *_ = setup
    _, h = token_for(op)
    op.is_active = False
    op.save()
    assert client.get(reverse("api:projects"), **h).status_code == 401


def test_me_and_projects_only_visible(client, setup):
    op, *_ = setup
    obj, h = token_for(op)
    me = client.get(reverse("api:me"), **h).json()
    assert me["username"] == "op" and me["token"]["name"] == "ci" and me["token"]["read_only"] is False
    data = client.get(reverse("api:projects"), **h).json()
    assert [p["slug"] for p in data["projects"]] == ["web"]
    assert data["projects"][0]["role"] == "runner"
    obj.refresh_from_db()
    assert obj.last_used_at is not None


def test_templates(client, setup):
    op, _, _, t = setup
    _, h = token_for(op)
    data = client.get(reverse("api:templates", args=["web"]), **h).json()
    assert data["templates"][0] == {
        "id": t.pk,
        "name": "Patch",
        "description": "",
        "kind": "playbook",
        "target": "site.yml",
        "inventory": "prod",
        "environment": None,
    }
    assert client.get(reverse("api:templates", args=["geheim"]), **h).status_code == 404


def test_start_run(client, setup):
    op, _, p, t = setup
    _, h = token_for(op)
    r = client.post(
        reverse("api:start", args=["web", t.pk]),
        data=json.dumps({"mode": "check"}),
        content_type="application/json",
        **h,
    )
    assert r.status_code == 201, r.content
    run = Run.objects.get()
    assert r.json()["id"] == run.pk and r.json()["status"] == "queued"
    assert r.json()["url"].endswith(reverse("runs:detail", args=["web", run.pk]))
    assert (run.mode, run.created_by) == ("check", op)
    ev = AuditEvent.objects.get(action="run.start")
    assert ev.data["via"] == "api" and ev.data["client"] == "ci"


@pytest.mark.parametrize("body", [{}, {"mode": "kaputt"}, "kein json"])
def test_start_run_bad_body(client, setup, body):
    op, _, _, t = setup
    _, h = token_for(op)
    payload = body if isinstance(body, str) else json.dumps(body)
    r = client.post(reverse("api:start", args=["web", t.pk]), data=payload, content_type="application/json", **h)
    assert r.status_code == 400
    assert not Run.objects.exists()


def test_start_run_rights(client, setup):
    _, viewer, _, t = setup
    _, h = token_for(viewer)
    r = client.post(
        reverse("api:start", args=["web", t.pk]), data='{"mode":"run"}', content_type="application/json", **h
    )
    assert r.status_code == 403


def test_read_only_token_cannot_write(client, setup):
    op, _, _, t = setup
    _, h = token_for(op, read_only=True)
    assert client.get(reverse("api:projects"), **h).status_code == 200
    r = client.post(
        reverse("api:start", args=["web", t.pk]), data='{"mode":"run"}', content_type="application/json", **h
    )
    assert r.status_code == 403
    assert r.json()["error"] == "Dieses Token darf nur lesen"


def test_start_blocked_by_plaintext_secret(client, setup):
    op, _, _, t = setup
    Template.objects.filter(pk=t.pk).update(extra_vars="db_password: geheim")
    _, h = token_for(op)
    r = client.post(
        reverse("api:start", args=["web", t.pk]), data='{"mode":"run"}', content_type="application/json", **h
    )
    assert r.status_code == 400
    assert "Klartext" in r.json()["error"]


def test_run_detail_output_cancel(client, setup):
    op, _, p, t = setup
    run = Run.objects.create(project=p, template=t, template_name=t.name, mode="run", status="running")
    RunLine.objects.bulk_create([RunLine(run=run, n=i, text=f"Zeile {i}") for i in range(1, 6)])
    Run.objects.filter(pk=run.pk).update(line_count=5)
    _, h = token_for(op)
    d = client.get(reverse("api:run", args=["web", run.pk]), **h).json()
    assert d["status"] == "running" and d["template"] == "Patch" and d["finished"] is False
    out = client.get(reverse("api:output", args=["web", run.pk]), {"after": 3}, **h).json()
    assert out["lines"] == [{"n": 4, "text": "Zeile 4"}, {"n": 5, "text": "Zeile 5"}]
    assert out["last"] == 5
    lst = client.get(reverse("api:runs", args=["web"]), {"status": "running"}, **h).json()
    assert [x["id"] for x in lst["runs"]] == [run.pk]
    r = client.post(reverse("api:cancel", args=["web", run.pk]), **h)
    assert r.status_code == 202
    run.refresh_from_db()
    assert run.cancel_requested


def test_run_detail_drift(client, setup):
    op, _, p, t = setup
    run = Run.objects.create(
        project=p,
        template=t,
        template_name=t.name,
        mode="check",
        status="success",
        stats={"w1": {"changed": 2}, "w2": {"changed": 0}},
    )
    _, h = token_for(op)
    d = client.get(reverse("api:run", args=["web", run.pk]), **h).json()
    assert d["drift_hosts"] == ["w1"] and d["schedule_id"] is None


def test_methods_and_csrf(client, setup):
    op, _, _, t = setup
    _, h = token_for(op)
    assert client.post(reverse("api:projects"), **h).status_code == 405
    assert client.get(reverse("api:start", args=["web", t.pk]), **h).status_code == 405
    # POST ohne CSRF-Token geht, weil nur Bearer-Tokens zählen
    from django.test import Client

    c = Client(enforce_csrf_checks=True)
    r = c.post(reverse("api:start", args=["web", t.pk]), data='{"mode":"check"}', content_type="application/json", **h)
    assert r.status_code == 201


def test_token_ui(client, setup):
    op, *_ = setup
    from mfa.models import TotpDevice

    TotpDevice.objects.create(user=op, confirmed_at=timezone.now())
    client.login(username="op", password=PW)
    url = reverse("api:tokens")
    r = client.post(url, {"name": "GitLab CI", "days": "90", "read_only": ""})
    assert r.status_code == 200
    html = r.content.decode()
    tok = ApiToken.objects.get()
    assert "tch_" in html and tok.name == "GitLab CI" and not tok.read_only
    assert (tok.expires_at - timezone.now()).days in (89, 90)
    assert AuditEvent.objects.filter(action="api_token.create").exists()
    # danach nie wieder sichtbar
    import re

    raw = re.search(r"tch_[0-9a-f]{8}_[A-Za-z0-9_-]{40,}", html).group(0)
    assert ApiToken.authenticate(raw) == tok
    assert raw not in client.get(url).content.decode()
    assert client.post(reverse("api:token_revoke", args=[tok.pk])).status_code == 302
    tok.refresh_from_db()
    assert tok.revoked_at is not None


def test_token_ui_other_users_token_404(client, setup):
    op, viewer, *_ = setup
    from mfa.models import TotpDevice

    TotpDevice.objects.create(user=viewer, confirmed_at=timezone.now())
    tok, _ = ApiToken.issue(op, name="x")
    client.login(username="viewer", password=PW)
    assert client.post(reverse("api:token_revoke", args=[tok.pk])).status_code == 404


def test_old_short_name_of_a_project_still_works(client, setup):
    from projects.models import Project, ProjectAlias

    op, *_ = setup
    _obj, raw = ApiToken.issue(op, name="ci")
    project = Project.objects.get(slug="web")
    Project.objects.filter(pk=project.pk).update(slug="ansible")
    ProjectAlias.objects.create(slug="web", project=project)
    r = client.get(reverse("api:runs", args=["web"]), HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert r.status_code == 200
