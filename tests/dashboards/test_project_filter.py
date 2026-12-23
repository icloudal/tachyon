"""Projektfilter: gilt für alle Widgets ohne eigenes Projekt, die letzte Wahl bleibt gespeichert"""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from dashboards.models import Dashboard
from projects.models import Membership, Project, Role
from runs.models import Run

PW = "Sehr-sicheres-Passwort-42"
LIST = {"title": "", "period": "", "text": "", "w": 8, "h": 6, "x": 0, "y": 0, "opts": {}}


@pytest.fixture
def world(client, db):
    user = get_user_model().objects.create_user(username="anna", password=PW)
    lin, win, secret = (Project.objects.create(name=n, slug=n.lower()) for n in ("Linux", "Windows", "Geheim"))
    for p in (lin, win):
        Membership.objects.create(project=p, user=user, role=Role.GUEST)
    for p in (lin, win, secret):
        Run.objects.create(project=p, template_name=f"Job {p.name}", status=Run.Status.SUCCESS)
    client.login(username="anna", password=PW)
    return user, lin, win


def board(user, *projects):
    layout = [{**LIST, "type": "recent", "project": p, "y": i * 6} for i, p in enumerate(projects)]
    return reverse("dashboards:show", args=[Dashboard.objects.create(user=user, name="B", layout=layout).pk])


def jobs(html):
    grid = html[html.index('id="dash-grid"') :]
    return {n for n in ("Linux", "Windows", "Geheim") if f"Job {n}" in grid}


def test_filter_is_applied_and_remembered(client, world):
    user, _lin, win = world
    url = board(user, None)
    assert jobs(client.get(url).content.decode()) == {"Linux", "Windows"}
    assert jobs(client.get(url + "?projekt=windows").content.decode()) == {"Windows"}
    assert jobs(client.get(url).content.decode()) == {"Windows"}  # auch ohne Angabe, auch beim nächsten Besuch
    user.refresh_from_db()
    assert user.dashboard_project == win
    assert jobs(client.get(url + "?zeitraum=7").content.decode()) == {"Windows"}
    client.get(url + "?projekt=alle")
    assert jobs(client.get(url).content.decode()) == {"Linux", "Windows"}


def test_widget_with_its_own_project_keeps_it(client, world):
    user, lin, _win = world
    assert jobs(client.get(board(user, lin.pk) + "?projekt=windows").content.decode()) == {"Linux"}


def test_foreign_project_is_never_shown(client, world):
    user, *_ = world
    html = client.get(board(user, None) + "?projekt=geheim").content.decode()
    assert jobs(html) == {"Linux", "Windows"} and "Geheim" not in html
    user.refresh_from_db()
    assert user.dashboard_project is None


def test_lost_membership_resets_the_filter(client, world):
    user, _lin, win = world
    url = board(user, None)
    client.get(url + "?projekt=windows")
    Membership.objects.filter(project=win).delete()
    assert jobs(client.get(url).content.decode()) == {"Linux"}


def test_editor_shows_everything(client, world):
    user, *_ = world
    url = board(user, None)
    client.get(url + "?projekt=windows")
    html = client.get(url + "bearbeiten").content.decode()
    assert 'data-project=""' in html and "proj-filter" not in html
