"""Copy a job template, labels, Galaxy/Automation Hub token"""

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential, Kind
from inventories.models import Inventory
from playbooks.models import Template, normalize_labels
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run
from runs.spec import build_spec

from .conftest import PW
from .test_templates import data


@pytest.fixture
def setup(project, make_user):
    for name, role in (("mgr", Role.MANAGER), ("op", Role.RUNNER)):
        Membership.objects.create(project=project, user=make_user(name), role=role)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    t = Template.objects.create(
        project=project,
        name="Patch",
        repository=repo,
        playbook="site.yml",
        inventory=inv,
        limit="web*",
        labels="linux, maintenance",
        survey_spec="- var: x\n  type: text\n",
    )
    return project, repo, inv, t


def galaxy(project, url="https://hub.example.ch/api/galaxy/content/published/", auth_url=""):
    c = Credential(project=project, name="hub", kind=Kind.GALAXY, params={"url": url, "auth_url": auth_url})
    c.set_secret("hub-token-123")
    c.save()
    return c


def test_copy_template(client, setup):
    project, *_, t = setup
    client.login(username="mgr", password=PW)
    r = client.post(reverse("playbooks:copy", args=["web", t.pk]))
    copy = Template.objects.exclude(pk=t.pk).get()
    assert r.status_code == 302 and r["Location"] == reverse("playbooks:edit", args=["web", copy.pk])
    assert copy.name == "Patch (copy)" and copy.limit == "web*" and copy.survey_spec == t.survey_spec
    assert copy.labels == t.labels
    client.post(reverse("playbooks:copy", args=["web", t.pk]))
    assert Template.objects.filter(name="Patch (copy 2)").exists()
    assert AuditEvent.objects.filter(action="template.copy").count() == 2
    client.login(username="op", password=PW)
    assert client.post(reverse("playbooks:copy", args=["web", t.pk])).status_code == 403


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Linux, Maintenance ,linux", "linux, maintenance"),
        ("", ""),
        (" a ,, b ", "a, b"),
        ("prod-db, ws_2025", "prod-db, ws_2025"),
    ],
)
def test_normalize_labels(raw, expected):
    assert normalize_labels(raw) == expected


def test_label_validation_and_filter(client, setup):
    project, repo, inv, t = setup
    client.login(username="mgr", password=PW)
    r = client.post(reverse("playbooks:create", args=["web"]), data(repo, inv, name="X", labels="ok, <script>"))
    assert r.status_code == 200
    r = client.post(reverse("playbooks:create", args=["web"]), data(repo, inv, name="Y", labels="Windows, maintenance"))
    assert r.status_code == 302
    assert Template.objects.get(name="Y").labels == "windows, maintenance"
    lst = reverse("playbooks:list", args=["web"])
    page = client.get(lst)
    assert page.context["labels"] == ["linux", "maintenance", "windows"]
    assert [x.name for x in client.get(lst + "?label=linux").context["templates"]] == ["Patch"]
    assert {x.name for x in client.get(lst + "?label=maintenance").context["templates"]} == {"Patch", "Y"}
    assert len(client.get(lst + "?label=nothing").context["templates"]) == 0


def test_galaxy_credential_in_spec(client, setup):
    project, repo, inv, t = setup
    hub = galaxy(project, auth_url="https://sso.example.ch/auth/realms/x/protocol/openid-connect/token")
    t.galaxy_credential = hub
    t.save()
    run = Run.objects.create(project=project, template=t, template_name=t.name, mode="run")
    spec = build_spec(run)
    assert spec["galaxy"] == {
        "url": "https://hub.example.ch/api/galaxy/content/published/",
        "auth_url": "https://sso.example.ch/auth/realms/x/protocol/openid-connect/token",
        "token": "hub-token-123",
    }


def test_galaxy_credential_form(client, setup):
    project, repo, inv, t = setup
    client.login(username="mgr", password=PW)
    url = reverse("credentials:create", args=["web"])
    base = {"name": "hub", "kind": "galaxy", "secret": "tok"}
    assert client.post(url, {**base, "param_url": "http://hub.example.ch/"}).status_code == 200  # https only
    assert client.post(url, {**base, "param_url": "https://hub.example.ch/api/galaxy/"}).status_code == 302
    c = Credential.objects.get(name="hub")
    assert c.params == {"url": "https://hub.example.ch/api/galaxy/", "auth_url": ""}
    # can be chosen in the template, other kinds cannot
    r = client.post(
        reverse("playbooks:edit", args=["web", t.pk]), data(repo, inv, name="Patch", galaxy_credential=c.pk)
    )
    assert r.status_code == 302
    t.refresh_from_db()
    assert t.galaxy_credential == c


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("roles/firewall/tasks/audit.yml", ("roles/firewall", "audit")),
        ("ansible/roles/firewall/tasks/main.yaml", ("ansible/roles/firewall", "main")),
        ("playbooks/site.yml", None),
        ("roles/firewall/handlers/main.yml", None),
        ("roles/firewall/tasks/sub/x.yml", None),
    ],
)
def test_as_role(path, expected):
    from playbooks.models import as_role

    assert as_role(path) == expected


def test_migration_converts_old_role_file_templates(setup):
    """Template from an older version: task file saved as a playbook (today the form prevents that)"""
    import importlib

    from django.apps import apps

    project, repo, inv, t = setup
    Template.objects.filter(pk=t.pk).update(playbook="roles/firewall/tasks/audit.yml")
    importlib.import_module("playbooks.migrations.0009_role_files_to_role_mode").convert(apps, None)
    t.refresh_from_db()
    assert (t.kind, t.role_path, t.role_tasks, t.playbook) == ("role", "roles/firewall", "audit", "")
    run = Run.objects.create(project=project, template=t, template_name=t.name, mode="check")
    assert build_spec(run)["role"] == {"path": "roles/firewall", "tasks": "audit"}
