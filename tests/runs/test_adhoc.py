"""Ad-hoc-Befehle"""

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential
from inventories.models import Inventory
from projects.models import Membership, Role
from runs.models import Run
from runs.spec import build_spec

from .conftest import PW


@pytest.fixture
def setup(project, make_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: queued.append(r.pk))
    mgr = make_user("mgr")
    Membership.objects.create(project=project, user=mgr, role=Role.MANAGER)
    op = make_user("op")
    Membership.objects.create(project=project, user=op, role=Role.RUNNER)
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\nw2\n")
    pw = Credential(project=project, name="sudo", kind="password")
    pw.set_secret("sudo-pw")
    pw.save()
    return mgr, inv, pw, queued


def post(client, **kw):
    data = {"pattern": "all", "module": "command", "args": "uptime", "forks": 5, "verbosity": 0, "mode": "run", **kw}
    return client.post(reverse("runs:adhoc", args=["web"]), data)


def test_start_adhoc(client, setup):
    mgr, inv, pw, queued = setup
    client.login(username="mgr", password=PW)
    assert client.get(reverse("runs:adhoc", args=["web"])).status_code == 200
    r = post(client, inventory=inv.pk, pattern="w1", become="on", become_credential=pw.pk)
    assert r.status_code == 302, r.content.decode()[:1500]
    run = Run.objects.get()
    assert run.template is None and run.template_name == "Ad-hoc: command" and run.limit == "w1"
    assert queued == [run.pk]
    spec = build_spec(run)
    assert spec["repo"] is None and spec["adhoc"]["module"] == "command" and spec["adhoc"]["pattern"] == "w1"
    assert spec["become"] and spec["become_password"] == "sudo-pw"
    assert "command" in spec["adhoc"]["allowed_modules"]
    ev = AuditEvent.objects.get(action="run.adhoc")
    assert ev.data["arguments"] == "uptime" and ev.data["hosts"] == "w1"


def test_runner_role_cannot_use_adhoc(client, setup):
    client.login(username="op", password=PW)
    assert client.get(reverse("runs:adhoc", args=["web"])).status_code == 403


@pytest.mark.parametrize(
    "data",
    [
        {"module": "raw"},
        {"args": "echo {{ lookup('pipe','id') }}"},
        {"pattern": "-i /etc/passwd"},
    ],
)
def test_invalid_input(client, setup, data):
    mgr, inv, pw, _ = setup
    client.login(username="mgr", password=PW)
    assert post(client, inventory=inv.pk, **data).status_code == 200
    assert not Run.objects.exists()


def test_rerun_adhoc(client, setup):
    mgr, inv, pw, queued = setup
    client.login(username="mgr", password=PW)
    post(client, inventory=inv.pk)
    old = Run.objects.get()
    Run.objects.filter(pk=old.pk).update(status="success")
    r = client.post(reverse("runs:rerun", args=["web", old.pk]))
    new = Run.objects.exclude(pk=old.pk).get()
    assert r.status_code == 302 and new.adhoc == old.adhoc and new.rerun_of == old
    page = client.get(reverse("runs:detail", args=["web", old.pk])).content.decode()
    assert "Ad-hoc: command" in page


def test_foreign_credential_not_selectable(client, setup, make_user):
    from projects.models import Project

    mgr, inv, pw, _ = setup
    other = Project.objects.create(name="B", slug="b", created_by=mgr)
    foreign = Credential(project=other, name="x", kind="password")
    foreign.set_secret("y")
    foreign.save()
    client.login(username="mgr", password=PW)
    assert post(client, inventory=inv.pk, become_credential=foreign.pk).status_code == 200
    assert not Run.objects.exists()
