import pytest
from django.urls import reverse

from audit.models import AuditEvent
from inventories.models import Inventory
from projects.models import Membership, Role
from repos.models import Repository

from .conftest import PW


@pytest.fixture
def manager(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


def login(client, u):
    assert client.login(username=u.username, password=PW)


def test_create_static_and_view_groups(client, project, manager):
    login(client, manager)
    r = client.post(
        reverse("inventories:create", args=["web"]),
        {"name": "prod", "kind": "static", "fmt": "ini", "content": "[web]\nweb-01\nweb-02\n"},
    )
    assert r.status_code == 302
    inv = Inventory.objects.get(name="prod")
    assert inv.host_count == 2
    html = client.get(reverse("inventories:detail", args=["web", inv.pk])).content.decode()
    assert "web-01" in html and "web-02" in html
    assert AuditEvent.objects.filter(action="inventory.create").exists()


def test_invalid_static_shows_error(client, project, manager):
    login(client, manager)
    r = client.post(
        reverse("inventories:create", args=["web"]),
        {"name": "x", "kind": "static", "fmt": "yaml", "content": "plugin: script\n"},
    )
    assert r.status_code == 200
    assert "Plugins sind in statischen Inventories nicht erlaubt" in r.content.decode()
    assert not Inventory.objects.exists()


@pytest.mark.parametrize("path", ["/etc/hosts", "../x.ini", "a/../../b", "", "-x"])
def test_repo_path_validated(client, project, manager, path):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    login(client, manager)
    r = client.post(
        reverse("inventories:create", args=["web"]), {"name": "x", "kind": "repo", "repository": repo.pk, "path": path}
    )
    assert r.status_code == 200
    assert not Inventory.objects.exists()


def test_repo_inventory_ok(client, project, manager):
    repo = Repository.objects.create(project=project, name="a", url="https://gitlab.example.com/a.git", branch="main")
    login(client, manager)
    r = client.post(
        reverse("inventories:create", args=["web"]),
        {"name": "x", "kind": "repo", "repository": repo.pk, "path": "inventories/prod.ini"},
    )
    assert r.status_code == 302


def test_guest_read_only(client, project, make_user):
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    login(client, g)
    assert client.get(reverse("inventories:list", args=["web"])).status_code == 200
    assert client.get(reverse("inventories:create", args=["web"])).status_code == 403


def test_textareas_from_browser_stored_with_lf(client, project, manager):
    login(client, manager)
    line = "web-01 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
    r = client.post(
        reverse("inventories:create", args=["web"]),
        {
            "name": "prod",
            "kind": "static",
            "fmt": "ini",
            "content": "[web]\r\nweb-01\r\n",
            "ssh_known_hosts": line + "\r\n",
        },
    )
    assert r.status_code == 302
    inv = Inventory.objects.get(name="prod")
    assert "\r" not in inv.content and "\r" not in inv.ssh_known_hosts
    assert inv.ssh_known_hosts == line
