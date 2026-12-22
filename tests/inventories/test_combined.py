import pytest
from django.urls import reverse

from inventories.models import Inventory
from projects.models import Membership, Project, Role
from runs.spec import _inventory_spec, known_hosts_of

from .conftest import PW


@pytest.fixture
def manager(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    assert u.is_active
    return u


@pytest.fixture
def parts(project):
    a = Inventory.objects.create(
        project=project, name="a", content="[web]\nweb-a\n", host_count=1, ssh_known_hosts="web-a ssh-ed25519 AAAA"
    )
    b = Inventory.objects.create(project=project, name="b", content="[db]\ndb-b\n", host_count=1)
    return a, b


def post(client, user, data):
    assert client.login(username=user.username, password=PW)
    return client.post(reverse("inventories:create", args=["web"]), {"name": "alle", "kind": "combined", **data})


def test_create_combined(client, project, manager, parts):
    a, b = parts
    r = post(client, manager, {"sources": [a.pk, b.pk], "pattern": "web:db"})
    assert r.status_code == 302
    inv = Inventory.objects.get(name="alle")
    assert inv.kind == "combined" and set(inv.sources.all()) == {a, b} and inv.pattern == "web:db"
    html = client.get(reverse("inventories:detail", args=["web", inv.pk])).content.decode()
    assert ">a</a>" in html and ">b</a>" in html and "web:db" in html


def test_combined_needs_source(client, project, manager, parts):
    r = post(client, manager, {"pattern": ""})
    assert r.status_code == 200 and not Inventory.objects.filter(name="alle").exists()


@pytest.mark.parametrize("pattern", ["web; rm -rf /", "-e x", "a b"])
def test_combined_pattern_validated(client, project, manager, parts, pattern):
    r = post(client, manager, {"sources": [parts[0].pk], "pattern": pattern})
    assert r.status_code == 200 and not Inventory.objects.filter(name="alle").exists()


def test_combined_no_nesting_or_foreign_sources(client, project, manager, parts, make_user):
    nested = Inventory.objects.create(project=project, name="n", kind="combined")
    other = Project.objects.create(name="Andere", slug="andere")
    foreign = Inventory.objects.create(project=other, name="f", content="[x]\nx\n")
    for pk in (nested.pk, foreign.pk):
        r = post(client, manager, {"sources": [pk]})
        assert r.status_code == 200 and not Inventory.objects.filter(name="alle").exists()


def test_spec_and_known_hosts(project, parts):
    a, b = parts
    inv = Inventory.objects.create(project=project, name="alle", kind="combined", pattern="web", ssh_known_hosts="x k")
    inv.sources.set([b, a])
    spec = _inventory_spec(inv)
    assert spec["kind"] == "combined" and spec["pattern"] == "web"
    assert [p["content"] for p in spec["parts"]] == [a.content, b.content]
    assert known_hosts_of(inv) == "x k\nweb-a ssh-ed25519 AAAA"


def test_keyscan_refused_for_combined(client, project, manager):
    inv = Inventory.objects.create(project=project, name="alle", kind="combined")
    assert client.login(username=manager.username, password=PW)
    r = client.post(reverse("inventories:keyscan", args=["web", inv.pk]))
    assert r.status_code == 302 and inv.ssh_known_hosts == ""
