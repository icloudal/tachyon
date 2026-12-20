"""Beschreibung (Kommentar) an Repositories, Inventories und Job-Templates, sichtbar in den Listen"""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def env(client, db):
    u = get_user_model().objects.create_user(username="mgr", password=PW)
    p = Project.objects.create(name="Web", slug="web")
    Membership.objects.create(project=p, user=u, role=Role.MANAGER)
    client.login(username="mgr", password=PW)
    repo = Repository.objects.create(
        project=p, name="r", url="https://git.example.org/a.git", branch="main", description="Playbooks der Webserver"
    )
    inv = Inventory.objects.create(
        project=p, name="i", kind="static", fmt="ini", content="h1\n", description="Produktion Rechenzentrum A"
    )
    Template.objects.create(
        project=p, name="t", repository=repo, playbook="a.yml", inventory=inv, description="Patcht alle Webserver"
    )
    return p


@pytest.mark.parametrize(
    "url,text",
    [
        ("repos:list", "Playbooks der Webserver"),
        ("inventories:list", "Produktion Rechenzentrum A"),
        ("playbooks:list", "Patcht alle Webserver"),
    ],
)
def test_description_shown_in_list(client, env, url, text):
    assert text in client.get(reverse(url, args=["web"])).content.decode()


def test_description_editable_in_forms(client, env):
    inv = Inventory.objects.get()
    r = client.post(
        reverse("inventories:edit", args=["web", inv.pk]),
        {"name": "i", "kind": "static", "fmt": "ini", "content": "h1\n", "description": "Neu"},
    )
    assert r.status_code == 302
    inv.refresh_from_db()
    assert inv.description == "Neu"
    repo = Repository.objects.get()
    html = client.get(reverse("repos:edit", args=["web", repo.pk])).content.decode()
    assert 'name="description"' in html
