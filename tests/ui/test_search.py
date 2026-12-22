"""Globale Suche und dunkles Design"""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from hosts.models import HostResult
from inventories.models import Inventory
from projects.models import Membership, Project, Role
from runs.models import Run

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def data(client, db):
    u = get_user_model().objects.create_user(username="ana", password=PW)
    mine = Project.objects.create(name="Webserver", slug="web")
    other = Project.objects.create(name="Geheim", slug="geheim")
    Membership.objects.create(project=mine, user=u, role=Role.GUEST)
    Inventory.objects.create(project=mine, name="prod-web", content="w\n")
    Inventory.objects.create(project=other, name="prod-geheim", content="g\n")
    run = Run.objects.create(project=mine, template_name="Patch", mode="run")
    foreign = Run.objects.create(project=other, template_name="Fremd", mode="run")
    HostResult.objects.create(project=mine, run=run, host="web-prod-01")
    client.login(username="ana", password=PW)
    return mine, run, foreign


def test_search_only_visible_projects(client, data):
    html = client.get(reverse("search"), {"q": "prod"}).content.decode()
    assert "prod-web" in html and "web-prod-01" in html
    assert "prod-geheim" not in html and "Geheim" not in html


def test_search_by_job_number(client, data):
    _, run, foreign = data
    html = client.get(reverse("search"), {"q": f"#{run.pk}"}).content.decode()
    assert reverse("runs:detail", args=["web", run.pk]) in html
    html = client.get(reverse("search"), {"q": str(foreign.pk)}).content.decode()
    assert "Fremd" not in html


def test_guest_gets_list_links_not_edit(client, data):
    from playbooks.models import Template

    html = client.get(reverse("search"), {"q": "prod"}).content.decode()
    assert reverse("inventories:detail", args=["web", Inventory.objects.get(name="prod-web").pk]) in html
    assert not Template.objects.exists()


def test_short_and_empty_query(client, data):
    assert "mindestens" in client.get(reverse("search"), {"q": "a"}).content.decode()
    assert client.get(reverse("search")).status_code == 200


def test_search_requires_login(client, db):
    assert client.get(reverse("search"), {"q": "prod"}).status_code == 302


def test_theme_from_cookie(client, data):
    assert 'data-theme="dark"' not in client.get(reverse("home")).content.decode()
    client.cookies["tachyon_theme"] = "dark"
    assert 'data-theme="dark"' in client.get(reverse("home")).content.decode()
    client.cookies["tachyon_theme"] = '"><script>'
    html = client.get(reverse("home")).content.decode()
    assert "data-theme" not in html.split("<head>")[0]
