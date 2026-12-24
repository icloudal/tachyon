"""Small helpers of the interface: starting from the search, last sign-ins, path suggestions, README"""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from audit.record import record
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(client):
    users = {n: get_user_model().objects.create_user(username=n) for n in ("chef", "visitor")}
    project = Project.objects.create(name="Web", slug="web")
    Membership.objects.create(project=project, user=users["chef"], role=Role.OWNER)
    Membership.objects.create(project=project, user=users["visitor"], role=Role.GUEST)
    repo = Repository.objects.create(project=project, name="r", url="https://git.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="p", kind="static", fmt="ini", content="x\n")
    t = Template.objects.create(project=project, name="Firewall", repository=repo, playbook="s.yml", inventory=inv)
    return users, project, repo, t


def test_start_from_search(client, world):
    users, _project, _repo, t = world
    start = reverse("runs:launch", args=["web", t.pk])
    client.force_login(users["chef"])
    quick = client.get("/search?q=fire&short=1").content.decode()
    assert start in quick and "<html" not in quick
    assert start in client.get("/search?q=fire").content.decode()
    client.force_login(users["visitor"])
    quick = client.get("/search?q=fire&short=1").content.decode()
    assert "Firewall" in quick and start not in quick


def test_last_sign_ins_only_own(client, world):
    chef, guest = world[0]["chef"], world[0]["visitor"]
    record("login.mfa", actor=chef, target="chef", data={"factor": "security_key", "device": "Blue"})
    record("login.mfa_failed", actor=chef, target="chef")
    record("login.mfa", actor=guest, target="visitor", data={"factor": "security_key", "device": "Foreign"})
    client.force_login(chef)
    r = client.get(reverse("mfa:setup"))
    assert [x["ok"] for x in r.context["logins"]] == [False, True]
    assert "Security key: Blue" in r.content.decode() and "Foreign" not in r.content.decode()


SNAP = {
    "commit": "a" * 40, "truncated": False,
    "files": [("README.md", 5), ("docs/README.md", 5), ("inventories/linux/production.yml", 5), ("site.yml", 5)],
    "texts": {"README.md": "# Hello", "inventories/linux/production.yml": "all: {}", "site.yml": "- hosts: all"},
}  # fmt: skip


def test_inventory_paths_and_readme(client, world, monkeypatch):
    users, _project, repo, _t = world
    monkeypatch.setattr("repos.views._snapshot", lambda r, refresh: SNAP)
    client.force_login(users["chef"])
    url = reverse("inventories:files", args=["web"])
    assert "inventories/linux/production.yml" in client.get(url, {"repository": repo.pk}).content.decode()
    assert "<option" not in client.get(url, {"repository": "9999999"}).content.decode()
    assert "<option" not in client.get(url, {"repository": "x"}).content.decode()
    assert client.get(reverse("repos:browse", args=["web", repo.pk])).context["file"] == "README.md"
    client.force_login(users["visitor"])
    assert client.get(url, {"repository": repo.pk}).status_code == 403
