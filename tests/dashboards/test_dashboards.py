"""Eigene Dashboards: Anordnung, Rechte, mehrere pro Person"""

import json

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from dashboards.catalog import standard
from dashboards.models import Dashboard, HomeDashboard
from dashboards.widgets import CATALOG, MAX_WIDGETS, clean_layout
from projects.models import Membership, Project, Role
from runs.models import Run
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401

pytestmark = pytest.mark.django_db
NEW = "dashboards:save_new"


def layout(*items):
    return json.dumps([{"type": i} if isinstance(i, str) else i for i in items])


@pytest.fixture
def user(client, tpl, make_user):  # noqa: F811
    u = make_user("ana")
    Membership.objects.create(project=tpl.project, user=u, role=Role.RUNNER)
    client.login(username="ana", password=PW)
    return u


def test_clean_layout_limits_and_defaults():
    out = clean_layout(
        layout(
            {"type": "recent", "w": 99, "h": 1, "title": "x" * 200, "project": "7", "text": "weg", "onclick": "x"},
            {"type": "note", "w": "4", "h": None, "text": "t" * 3000},
        )
    )
    assert out[0] == {
        "type": "recent", "w": 24, "h": 6, "x": None, "y": None, "title": "x" * 80, "project": 7, "text": "", "period": "", "opts": {},
    }  # fmt: skip
    assert out[1]["w"] == 4 and out[1]["h"] == CATALOG["note"].h and len(out[1]["text"]) == 2000
    for bad in ("", "{}", "[1]", '[{"type": "evil"}]', layout(*["note"] * (MAX_WIDGETS + 1))):
        with pytest.raises(ValidationError):
            clean_layout(bad)
    assert clean_layout(json.dumps(standard())) == standard()


def test_every_widget_renders(client, user, tpl):  # noqa: F811
    from django.utils import timezone

    now = timezone.now()
    for status in ("success", "failed", "running"):
        Run.objects.create(
            project=tpl.project, template=tpl, template_name="T", mode="check", status=status,
            started_at=now, finished_at=now, stats={"h1": {"changed": 1}},
        )  # fmt: skip
    client.post(reverse(NEW), {"name": "Alle", "layout": layout(*CATALOG), "refresh": "60", "period": "7"})
    board = Dashboard.objects.get()
    html = client.get(reverse("dashboards:show", args=[board.pk])).content.decode()
    for key in CATALOG:
        assert f'data-type="{key}"' in html
    assert 'data-refresh="60"' in html and 'style="' not in html
    assert client.get(reverse("dashboards:edit", args=[board.pk])).status_code == 200


def test_several_boards_default_copy_and_delete(client, user):
    client.post(reverse(NEW), {"name": "Betrieb", "layout": layout("recent"), "refresh": "0", "is_default": "on"})
    client.post(reverse(NEW), {"name": "Team", "layout": layout("note"), "refresh": "0", "is_default": "on"})
    a, b = Dashboard.objects.get(name="Betrieb"), Dashboard.objects.get(name="Team")
    assert HomeDashboard.objects.get().board == b and a.pk != b.pk
    assert "is-note" in client.get(reverse("home")).content.decode()
    assert "is-projects" in client.get(reverse("dashboards:standard")).content.decode()
    data = {"name": "Team", "layout": layout("note", "rate"), "refresh": "0", "is_default": "on", "copy": "1"}
    client.post(reverse("dashboards:save", args=[b.pk]), data)
    copy = Dashboard.objects.get(name="Team 2")
    assert len(copy.layout) == 2
    b.refresh_from_db()
    assert len(b.layout) == 1 and HomeDashboard.objects.get().board == b
    client.post(reverse("dashboards:delete", args=[b.pk]))
    assert "is-projects" in client.get(reverse("home")).content.decode()


def test_errors_keep_the_arrangement(client, user):
    client.post(reverse(NEW), {"name": "A", "layout": layout("note"), "refresh": "0"})
    for data in ({"name": "A"}, {"name": ""}):
        r = client.post(reverse(NEW), {**data, "layout": layout("slow", "drift"), "refresh": "0"})
        html = r.content.decode()
        assert r.status_code == 422 and 'data-type="slow"' in html and 'data-type="drift"' in html
    r = client.post(reverse(NEW), {"name": "B", "layout": "kaputt", "refresh": "0"})
    assert r.status_code == 422 and Dashboard.objects.count() == 1


def test_only_own_boards(client, user, make_user):  # noqa: F811
    other = Dashboard.objects.create(user=make_user("ben"), name="Privat", layout=[])
    for name in ("show", "edit"):
        assert client.get(reverse(f"dashboards:{name}", args=[other.pk])).status_code == 404
    for name in ("save", "delete"):
        assert client.post(reverse(f"dashboards:{name}", args=[other.pk])).status_code == 404
    assert "Privat" not in client.get(reverse("home")).content.decode()


def test_no_data_from_foreign_projects(client, user):
    secret = Project.objects.create(name="Geheimprojekt", slug="geheim")
    Run.objects.create(project=secret, template_name="Fremdjob", mode="run", status="failed")
    items = [{"type": k, "project": secret.pk} for k in CATALOG if k != "note"]
    client.post(reverse(NEW), {"name": "X", "layout": json.dumps(items), "refresh": "0"})
    html = client.get(reverse("dashboards:show", args=[Dashboard.objects.get().pk])).content.decode()
    assert "Geheimprojekt" not in html and "Fremdjob" not in html and "Kein Zugriff" in html
    r = client.post(reverse("dashboards:widget"), {"type": "recent", "project": secret.pk})
    assert "Fremdjob" not in r.content.decode()


def test_note_is_escaped_and_widget_endpoint(client, user):
    r = client.post(
        reverse("dashboards:widget"), {"type": "note", "text": "<script>alert(1)</script>", "title": '"><b>'}
    )
    html = r.content.decode()
    assert "<script>" not in html and '"><b>' not in html
    assert client.post(reverse("dashboards:widget"), {"type": "evil"}).status_code == 400
    assert client.get(reverse("dashboards:widget")).status_code == 405
    r = client.post(reverse("dashboards:widget"), {"type": "note", "text": "javascript:alert(1) https://example.org"})
    assert 'href="javascript' not in r.content.decode() and 'href="https://example.org"' in r.content.decode()


def test_period_of_board_and_session_written_only_on_change(client, user):
    client.post(reverse(NEW), {"name": "P", "layout": layout("trend"), "refresh": "30", "period": "24h"})
    url = reverse("dashboards:show", args=[Dashboard.objects.get().pk])
    assert "letzte 24 Std." in client.get(url).content.decode()
    assert "letzte 7 Tage" in client.get(url + "?zeitraum=7").content.decode()
    # Automatische Aktualisierung darf die Sitzung nicht verlängern
    assert "sessionid" not in client.get(url + "?zeitraum=7").cookies
    assert "sessionid" not in client.get(url).cookies


def test_limit_per_person(client, user, monkeypatch):
    monkeypatch.setattr("dashboards.views.MAX_DASHBOARDS", 1)
    for name in ("A", "B"):
        r = client.post(reverse(NEW), {"name": name, "layout": layout("note"), "refresh": "0"})
    assert r.status_code == 422 and Dashboard.objects.count() == 1


def test_share_with_project_view_edit_and_revoke(client, user, tpl, make_user):  # noqa: F811
    from tests.runs.conftest import PW

    client.login(username="owner", password=PW)
    data = {"name": "Team", "layout": layout("note", "recent"), "refresh": "0", "share_project": tpl.project_id}
    client.post(reverse(NEW), data)
    board = Dashboard.objects.get()
    show, edit, save = (reverse(f"dashboards:{n}", args=[board.pk]) for n in ("show", "edit", "save"))
    make_user("fremd")
    client.login(username="fremd", password=PW)
    assert client.get(show).status_code == 404 and client.post(save, data).status_code == 404
    client.login(username="ana", password=PW)
    assert "is-note" in client.get(show).content.decode() and "owner" in client.get(reverse("home")).content.decode()
    assert client.get(edit).status_code == 403 and client.post(save, data).status_code == 403
    client.post(reverse("dashboards:set_home", args=[board.pk]), {"on": "1"})
    assert "is-note" in client.get(reverse("home")).content.decode()
    # Kopieren darf, wer es sieht: die Kopie ist privat
    client.post(save, {**data, "copy": "1"})
    mine = Dashboard.objects.get(user=user)
    assert not mine.is_shared and mine.name == "Team"
    Dashboard.objects.filter(pk=board.pk).update(share_edit=True)
    client.post(save, {"name": "Neu", "layout": layout("rate"), "refresh": "0", "share_project": ""})
    board.refresh_from_db()
    # Bearbeiten ja, aber Besitz und Freigabe bleiben
    assert board.name == "Neu" and board.user.username == "owner" and board.share_project_id == tpl.project_id
    assert client.post(reverse("dashboards:delete", args=[board.pk])).status_code == 404
    Membership.objects.filter(user=user).delete()
    assert client.get(show).status_code == 404
    assert "is-projects" in client.get(reverse("home")).content.decode()  # nicht mehr geteilt: Übersicht statt Fehler


def test_share_only_where_allowed(client, user, tpl):  # noqa: F811
    data = {"name": "X", "layout": layout("note"), "refresh": "0", "share_project": tpl.project_id}
    assert client.post(reverse(NEW), data).status_code == 422  # Operator darf im Projekt nichts bearbeiten
    from teams.models import Team, TeamMember

    team = Team.objects.create(name="Netz")
    data = {**data, "share_project": "", "share_team": team.pk}
    client.post(reverse(NEW), data)
    assert not Dashboard.objects.filter(share_team=team).exists()
    TeamMember.objects.create(team=team, user=user)
    client.post(reverse(NEW), {**data, "name": "Y"})
    assert Dashboard.objects.get(name="Y").share_team == team


@pytest.mark.django_db(transaction=True)
def test_migration_keeps_home(make_user):  # noqa: F811
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    u = make_user("alt")
    ex = MigrationExecutor(connection)
    ex.migrate([("dashboards", "0001_initial")])
    try:
        old = ex.loader.project_state([("dashboards", "0001_initial")]).apps.get_model("dashboards", "Dashboard")
        pk = old.objects.create(user_id=u.pk, name="A", layout=[], is_default=True).pk
    finally:
        ex = MigrationExecutor(connection)
        ex.migrate([key for key in ex.loader.graph.leaf_nodes() if key[0] == "dashboards"])
    assert HomeDashboard.objects.get(user=u).board_id == pk


def test_tabs_and_slideshow(client, user):  # noqa: F811
    html = client.get(reverse("home")).content.decode()
    assert 'data-slide="30" aria-current="page"' in html and 'data-tv="pause"' not in html  # nur die Übersicht
    data = {"layout": layout("note"), "refresh": "0"}
    for name, slide in (("A", "10"), ("B", "60"), ("C", "0")):
        client.post(reverse(NEW), {**data, "name": name, "slide": slide})
    html = client.get(reverse("dashboards:show", args=[Dashboard.objects.get(name="B").pk])).content.decode()
    # Die mitgelieferte Übersicht läuft nicht mit, sobald es zwei eigene gibt
    assert [html.count(f'data-slide="{n}"') for n in (0, 10, 60, 30)] == [2, 1, 1, 0]
    assert html.count('aria-current="page"') == 2 and 'data-tv="pause"' in html  # Menü und Tab
    assert client.post(reverse(NEW), {**data, "name": "D", "slide": "7"}).status_code == 422


def test_minimum_size_per_chart(client, user):  # noqa: F811
    def size(visual):
        r = client.post(reverse("dashboards:widget"), {"type": "chart", "opts": json.dumps({"visual": visual})})
        html = r.content.decode()
        return [html.split(f'data-min-{k}="')[1].split('"')[0] for k in "wh"]

    assert size("heatmap") == ["8", "8"] and size("number") == ["3", "4"]


def test_rename_in_tab(client, user, tpl):  # noqa: F811
    from tests.runs.conftest import PW

    owner = tpl.project.created_by
    a = Dashboard.objects.create(user=owner, name="A", layout=[], share_project=tpl.project)
    Dashboard.objects.create(user=owner, name="B", layout=[])
    url = reverse("dashboards:rename", args=[a.pk])
    assert client.post(url, {"name": "X"}).status_code == 403  # sieht es nur
    client.login(username="owner", password=PW)
    assert [client.post(url, {"name": n}).status_code for n in ("", "B", " Neu <b> ")] == [400, 409, 204]
    a.refresh_from_db()
    html = client.get(reverse("dashboards:show", args=[a.pk])).content.decode()
    assert a.name == "Neu <b>" and "Neu &lt;b&gt;" in html and f'data-rename="{url}"' in html


def test_overview_is_edited_in_place(client, user, tpl):  # noqa: F811
    start = reverse("dashboards:create") + "?uebersicht=1"
    page = client.get(start).content.decode()
    assert 'name="overview" value="1"' in page and 'value="Übersicht"' in page
    data = {
        "name": "Übersicht",
        "refresh": "0",
        "overview": "1",
        "layout": layout({"type": "note", "w": 8, "h": 8, "text": "Meins"}),
    }
    for _ in range(2):  # zweimal gespeichert, trotzdem nur eine
        r = client.post(reverse("dashboards:save_new"), data)
        assert r.status_code == 302, r.context["form"].errors
    board = Dashboard.objects.get(user=user)
    assert board.is_overview
    for url in (reverse("home"), reverse("dashboards:standard")):
        html = client.get(url).content.decode()
        assert "Meins" in html and html.count(f'href="{reverse("dashboards:standard")}"') == 0
    assert client.get(start).url == reverse("dashboards:edit", args=[board.pk])
    # Eine Kopie ist ein gewöhnliches Dashboard
    client.post(reverse("dashboards:save", args=[board.pk]), {**data, "copy": "1"})
    assert Dashboard.objects.filter(user=user, is_overview=True).count() == 1 and user.dashboards.count() == 2
    # Zurücksetzen: die mitgelieferte erscheint wieder
    client.post(reverse("dashboards:delete", args=[board.pk]))
    html = client.get(reverse("dashboards:standard")).content.decode()
    assert "Meins" not in html and "is-projects" in html
