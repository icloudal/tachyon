import pytest
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential, Kind
from projects.models import Membership, Project, Role
from repos.models import Repository

from .conftest import PW


@pytest.fixture
def manager(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


def cred(project, kind=Kind.TOKEN, name="tok"):
    c = Credential(project=project, name=name, kind=kind)
    c.set_secret("glpat-1234567890abcdef")
    c.save()
    return c


def login(client, u):
    assert client.login(username=u.username, password=PW)


def test_create_repo(client, project, manager):
    login(client, manager)
    c = cred(project)
    r = client.post(
        reverse("repos:create", args=["web"]),
        {
            "name": "ansible",
            "url": "https://gitlab.example.com/infra/ansible.git",
            "branch": "main",
            "credential": c.pk,
            "ssh_known_hosts": "",
        },
    )
    assert r.status_code == 302
    repo = Repository.objects.get(project=project, name="ansible")
    assert repo.credential == c
    assert AuditEvent.objects.filter(action="repository.create").exists()


def test_bad_url_rejected(client, project, manager):
    login(client, manager)
    r = client.post(reverse("repos:create", args=["web"]), {"name": "x", "url": "file:///etc/passwd", "branch": "main"})
    assert r.status_code == 200
    assert not Repository.objects.exists()


def test_credential_of_other_project_rejected(client, project, manager):
    other = Project.objects.create(name="B", slug="b")
    c = cred(other)
    login(client, manager)
    r = client.post(
        reverse("repos:create", args=["web"]),
        {"name": "x", "url": "https://gitlab.example.com/a.git", "branch": "main", "credential": c.pk},
    )
    assert r.status_code == 200
    assert not Repository.objects.exists()


def test_password_credential_not_allowed(client, project, manager):
    c = cred(project, kind=Kind.PASSWORD, name="pw")
    login(client, manager)
    r = client.post(
        reverse("repos:create", args=["web"]),
        {"name": "x", "url": "https://gitlab.example.com/a.git", "branch": "main", "credential": c.pk},
    )
    assert r.status_code == 200
    assert not Repository.objects.exists()


def test_ssh_url_requires_ssh_key_and_known_hosts(client, project, manager):
    c = cred(project)
    login(client, manager)
    r = client.post(
        reverse("repos:create", args=["web"]),
        {
            "name": "x",
            "url": "git@gitlab.example.com:a/b.git",
            "branch": "main",
            "credential": c.pk,
            "ssh_known_hosts": "",
        },
    )
    html = r.content.decode()
    assert "SSH-URLs brauchen einen SSH-Key" in html
    assert "SSH-Host-Key" in html


def test_branch_validated(client, project, manager):
    login(client, manager)
    r = client.post(
        reverse("repos:create", args=["web"]),
        {"name": "x", "url": "https://gitlab.example.com/a.git", "branch": "--evil"},
    )
    assert r.status_code == 200
    assert not Repository.objects.exists()


def test_guest_sees_but_cannot_edit(client, project, make_user):
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    login(client, g)
    assert client.get(reverse("repos:list", args=["web"])).status_code == 200
    assert client.get(reverse("repos:create", args=["web"])).status_code == 403


def test_delete_post_only(client, project, manager):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    login(client, manager)
    url = reverse("repos:delete", args=["web", repo.pk])
    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 302
    assert not Repository.objects.exists()


def test_connection_test_view(client, project, manager, monkeypatch):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    monkeypatch.setattr("repos.views.ls_remote", lambda r: ["main", "dev"])
    login(client, manager)
    r = client.post(reverse("repos:test", args=["web", repo.pk]), HTTP_HX_REQUEST="true")
    html = r.content.decode()
    assert "Verbindung erfolgreich" in html and "2 Branches" in html
    assert AuditEvent.objects.filter(action="repository.test").exists()


def test_connection_test_branch_missing(client, project, manager, monkeypatch):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="prod")
    monkeypatch.setattr("repos.views.ls_remote", lambda r: ["main"])
    login(client, manager)
    html = client.post(reverse("repos:test", args=["web", repo.pk]), HTTP_HX_REQUEST="true").content.decode()
    assert "Branch prod nicht gefunden" in html


def test_connection_test_requires_post_and_run_right(client, project, make_user):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    login(client, g)
    url = reverse("repos:test", args=["web", repo.pk])
    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 403


def test_known_hosts_from_browser_textarea_stored_with_lf(client, project, manager):
    login(client, manager)
    line = "gitlab.example.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
    r = client.post(
        reverse("repos:create", args=["web"]),
        {
            "name": "x",
            "url": "https://gitlab.example.com/a/b.git",
            "branch": "main",
            "ssh_known_hosts": line + "\r\n" + line + "\r\n",
        },
    )
    assert r.status_code == 302
    assert Repository.objects.get(name="x").ssh_known_hosts == line + "\n" + line


def test_connection_test_singular_branch(client, project, manager, monkeypatch):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    monkeypatch.setattr("repos.views.ls_remote", lambda r: ["main"])
    login(client, manager)
    html = client.post(reverse("repos:test", args=["web", repo.pk]), HTTP_HX_REQUEST="true").content.decode()
    assert "1 Branch" in html and "1 Branches" not in html
