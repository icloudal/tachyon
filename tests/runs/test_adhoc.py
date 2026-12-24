"""Ad hoc commands"""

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


@pytest.fixture
def windows(project):
    from credentials.models import CredentialType

    cred = Credential(project=project, name="win", kind="custom", params={"user": "DOM\\svc"})
    cred.credential_type = CredentialType.objects.get(name="Windows (WinRM)")
    cred.set_secret('{"password": "win-pw"}')
    cred.save()
    return cred


def test_windows_signs_in_with_user_and_password(client, setup, windows):
    mgr, inv, pw, _ = setup
    client.login(username="mgr", password=PW)
    page = client.get(reverse("runs:adhoc", args=["web"])).content.decode()
    assert '<option value="windows" selected>' in page  # only a Windows sign-in in the project, no SSH key
    data = {"platform": "windows", "module": "win_shell", "args": "Get-Service", "login_credential": windows.pk}
    assert post(client, inventory=inv.pk, become="on", become_credential=pw.pk, **data).status_code == 302
    spec = build_spec(Run.objects.get())
    assert spec["credential_vars"] == {"ansible_user": "DOM\\svc", "ansible_password": "win-pw"}
    assert "win-pw" in spec["secrets"] and not spec["become"] and "become_password" not in spec
    assert "win-pw" not in str(Run.objects.get().adhoc)


@pytest.mark.parametrize("system,module", [("windows", "ping"), ("linux", "win_ping"), ("macos", "win_ping")])
def test_module_must_fit_the_system(client, setup, system, module):
    mgr, inv, pw, _ = setup
    client.login(username="mgr", password=PW)
    r = post(client, inventory=inv.pk, platform=system, module=module, args="")
    assert "does not run on the chosen target system" in r.content.decode() and not Run.objects.exists()


def test_deleted_login_stops_the_job(client, setup, windows):
    mgr, inv, pw, _ = setup
    client.login(username="mgr", password=PW)
    post(client, inventory=inv.pk, platform="windows", module="win_ping", args="", login_credential=windows.pk)
    windows.delete()
    with pytest.raises(ValueError, match="deleted"):
        build_spec(Run.objects.get())


def test_runner_installs_the_windows_collection_once(tmp_path, monkeypatch):
    from runner import job

    asked = []
    monkeypatch.setattr(job, "cached_requirements", lambda spec, folder, *a: asked.append(folder) or 0)
    monkeypatch.setattr(job, "SYSTEM_COLLECTIONS", str(tmp_path / "image"))
    repo = tmp_path / "repo"
    repo.mkdir()

    def go(module):
        return job.windows_modules({"adhoc": {"module": module}}, repo, tmp_path, {}, 0, str, print)

    assert go("ping") == 0 and not asked
    assert go("win_ping") == 0
    assert "ansible.windows" in (asked[0] / "collections/requirements.yml").read_text()
    (tmp_path / "image/ansible_collections/ansible/windows").mkdir(parents=True)
    assert go("win_ping") == 0 and len(asked) == 1
