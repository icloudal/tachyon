"""Environments: variables and environment variables per project, can be assigned to a job template"""

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from environments.models import Environment
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository

from .conftest import PW


@pytest.fixture
def mgr(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


def login(client, user):
    client.login(username=user.username, password=PW)


def env_data(**kw):
    d = {"name": "Production", "description": "", "variables": "", "env_vars": ""}
    d.update(kw)
    return d


def create(client, **kw):
    return client.post(reverse("environments:create", args=["web"]), env_data(**kw))


def test_create_and_list(client, mgr):
    login(client, mgr)
    r = create(
        client, description="RZ A", variables="app_version: 2\nntp: [a, b]\n", env_vars="HTTPS_PROXY=http://p:3128"
    )
    assert r.status_code == 302
    e = Environment.objects.get()
    assert e.variables_dict() == {"app_version": 2, "ntp": ["a", "b"]}
    assert e.env_vars_dict() == {"HTTPS_PROXY": "http://p:3128"}
    html = client.get(reverse("environments:list", args=["web"])).content.decode()
    assert "Production" in html and "RZ A" in html
    ev = AuditEvent.objects.get(action="environment.create")
    assert ev.target == "Production"


def test_name_unique_per_project(client, mgr):
    login(client, mgr)
    assert create(client).status_code == 302
    assert create(client).status_code == 200
    assert Environment.objects.count() == 1


@pytest.mark.parametrize("variables", ["- a\n- b\n", "a: [\n", "text only"])
def test_variables_must_be_mapping(client, mgr, variables):
    login(client, mgr)
    assert create(client, variables=variables).status_code == 200
    assert not Environment.objects.exists()


@pytest.mark.parametrize("variables", ["db_password: secret", "api:\n  token: abc123", "awsSecretAccessKey: x"])
def test_variables_reject_plaintext_secrets(client, mgr, variables):
    login(client, mgr)
    r = create(client, variables=variables)
    assert r.status_code == 200
    assert "plaintext" in r.content.decode()
    assert not Environment.objects.exists()


def test_variables_allow_jinja_reference(client, mgr):
    login(client, mgr)
    assert create(client, variables='db_password: "{{ vault_db_password }}"').status_code == 302


@pytest.mark.parametrize(
    "line",
    [
        "PATH=/tmp",
        "LD_PRELOAD=/x.so",
        "PYTHONPATH=/x",
        "GIT_SSH_COMMAND=ssh -o StrictHostKeyChecking=no",
        "ANSIBLE_HOST_KEY_CHECKING=False",
        "ANSIBLE_SSH_ARGS=-o StrictHostKeyChecking=no",
        "ANSIBLE_SSH_COMMON_ARGS=-o StrictHostKeyChecking=no",
        "ANSIBLE_CONFIG=/tmp/a.cfg",
        "TACHYON_GIT_TOKEN=x",
        "DB_PASSWORD=secret",
        "1ABC=x",
        "A B=x",
        "WITHOUT_EQUALS",
    ],
)
def test_env_vars_rejected(client, mgr, line):
    login(client, mgr)
    assert create(client, env_vars=line).status_code == 200
    assert not Environment.objects.exists()


def test_env_vars_parsing(client, mgr):
    login(client, mgr)
    r = create(client, env_vars="# Comment\n\nNO_PROXY=localhost,.internal\nANSIBLE_STDOUT_CALLBACK=yaml\nEMPTY=\n")
    assert r.status_code == 302
    assert Environment.objects.get().env_vars_dict() == {
        "NO_PROXY": "localhost,.internal",
        "ANSIBLE_STDOUT_CALLBACK": "yaml",
        "EMPTY": "",
    }


def test_env_vars_duplicate_rejected(client, mgr):
    login(client, mgr)
    assert create(client, env_vars="A=1\nA=2").status_code == 200


def test_rights(client, project, make_user):
    viewer = make_user("viewer")
    Membership.objects.create(project=project, user=viewer, role=Role.GUEST)
    outsider = make_user("outsider")
    Environment.objects.create(project=project, name="Test")
    login(client, viewer)
    assert client.get(reverse("environments:list", args=["web"])).status_code == 200
    assert client.get(reverse("environments:create", args=["web"])).status_code == 403
    client.logout()
    login(client, outsider)
    assert client.get(reverse("environments:list", args=["web"])).status_code == 404


def test_edit_and_delete(client, mgr, project):
    e = Environment.objects.create(project=project, name="Test", variables="a: 1")
    login(client, mgr)
    r = client.post(reverse("environments:edit", args=["web", e.pk]), env_data(name="Test", variables="a: 2"))
    assert r.status_code == 302
    e.refresh_from_db()
    assert e.variables_dict() == {"a": 2}
    assert client.get(reverse("environments:delete", args=["web", e.pk])).status_code == 405
    assert client.post(reverse("environments:delete", args=["web", e.pk])).status_code == 302
    assert not Environment.objects.exists()
    assert AuditEvent.objects.filter(action="environment.delete").exists()


def _template(project, **kw):
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    return Template.objects.create(project=project, name="t", repository=repo, playbook="site.yml", inventory=inv, **kw)


def test_delete_in_use_is_refused(client, mgr, project):
    e = Environment.objects.create(project=project, name="Test")
    _template(project, environment=e)
    login(client, mgr)
    r = client.post(reverse("environments:delete", args=["web", e.pk]), follow=True)
    assert Environment.objects.exists()
    assert "is still used by job templates" in r.content.decode()


def test_template_form_offers_only_own_project_environments(client, mgr, project, make_user):
    from projects.models import Project

    other = Project.objects.create(name="Other", slug="other")
    Environment.objects.create(project=other, name="Foreign")
    own = Environment.objects.create(project=project, name="Own")
    t = _template(project)
    login(client, mgr)
    html = client.get(reverse("playbooks:edit", args=["web", t.pk])).content.decode()
    assert "Own" in html and "Foreign" not in html
    foreign = Environment.objects.get(name="Foreign")
    d = {
        "name": "t",
        "repository": t.repository_id,
        "playbook": "site.yml",
        "inventory": t.inventory_id,
        "environment": foreign.pk,
        "timeout_seconds": 3600,
        "forks": 5,
        "verbosity": 0,
    }
    assert client.post(reverse("playbooks:edit", args=["web", t.pk]), d).status_code == 200
    d["environment"] = own.pk
    assert client.post(reverse("playbooks:edit", args=["web", t.pk]), d).status_code == 302
    t.refresh_from_db()
    assert t.environment == own


def test_spec_merges_variables_template_wins(project):
    from runs.models import Run
    from runs.spec import build_spec

    e = Environment.objects.create(
        project=project, name="Prod", variables="stage: prod\nntp: a\n", env_vars="HTTPS_PROXY=http://p:3128\n"
    )
    t = _template(project, environment=e, extra_vars="ntp: b\n")
    run = Run.objects.create(project=project, template=t, template_name=t.name, mode="run")
    spec = build_spec(run)
    assert spec["extra_vars"] == {"stage": "prod", "ntp": "b"}
    assert spec["env"] == {"HTTPS_PROXY": "http://p:3128"}


def test_spec_without_environment(project):
    from runs.models import Run
    from runs.spec import build_spec

    t = _template(project, extra_vars="a: 1")
    spec = build_spec(Run.objects.create(project=project, template=t, template_name=t.name, mode="run"))
    assert spec["extra_vars"] == {"a": 1}
    assert spec["env"] == {}


def test_run_records_environment_name(client, project, mgr, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda run: None)
    e = Environment.objects.create(project=project, name="Prod")
    t = _template(project, environment=e)
    login(client, mgr)
    r = client.post(reverse("runs:start", args=["web", t.pk]), {"mode": "check"})
    assert r.status_code == 302
    from runs.models import Run

    run = Run.objects.get()
    assert run.environment_name == "Prod"
    assert "Prod" in client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()


def test_run_blocked_when_environment_has_plaintext_secret(client, project, mgr, monkeypatch):
    """Old data or values changed directly in the DB: the start is refused anyway"""
    monkeypatch.setattr("runs.views.enqueue", lambda run: None)
    e = Environment.objects.create(project=project, name="Prod", variables="db_password: secret")
    t = _template(project, environment=e)
    login(client, mgr)
    r = client.post(reverse("runs:start", args=["web", t.pk]), {"mode": "run"}, follow=True)
    from runs.models import Run

    assert not Run.objects.exists()
    assert "plaintext" in r.content.decode()


def test_nav_link(client, mgr):
    login(client, mgr)
    html = client.get(reverse("environments:list", args=["web"])).content.decode()
    assert 'data-label="Environments"' in html
    assert 'aria-current="page"' in html
