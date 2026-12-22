"""Sortieren langer Listen auf dem Server: erlaubte Spalten, Links, NULL am Ende"""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.urls import reverse
from django.utils import timezone

from audit.record import record
from dashboards.jobs import SORT
from hosts.models import store
from hosts.views import RESULT_COLUMNS
from runs.listing import COLUMNS
from runs.models import Run, SavedFilter
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401
from ui import sorting
from workflows.models import WorkflowRun
from workflows.views import RUN_COLUMNS

pytestmark = pytest.mark.django_db


@pytest.fixture
def runs(tpl, client):  # noqa: F811
    """web2 (90 s, 1 Host), web10 (5 s, 3 Hosts), Ärger (läuft noch, ohne Dauer und Hosts), web2 (90 s, 2 Hosts)"""
    out, now = [], timezone.now()
    for i, (name, seconds, hosts, status) in enumerate(
        [
            ("web2", 90, 1, "success"),
            ("web10", 5, 3, "failed"),
            ("Ärger", None, 0, "running"),
            ("web2", 90, 2, "success"),
        ]
    ):
        run = Run.objects.create(
            project=tpl.project, template=tpl, template_name=name, mode="run", status=status,
            stats={f"h{n}": {"ok": 1} for n in range(hosts)}, created_by=tpl.project.created_by if i else None,
        )  # fmt: skip
        start = now - timedelta(hours=4 - i)
        end = start + timedelta(seconds=seconds) if seconds else None
        Run.objects.filter(pk=run.pk).update(created_at=start, started_at=start, finished_at=end)
        run.refresh_from_db()
        store(run)
        out.append(run)
    client.login(username="owner", password=PW)
    return out


def order(client, url, runs, key="runs"):
    r = client.get(url)
    assert r.status_code == 200
    index = {x.pk: n for n, x in enumerate(runs)}
    return [index[x.pk] for x in r.context[key]]


@pytest.mark.parametrize("page", ["list", "dashboard"])
def test_jobs_order(client, runs, page):
    url = reverse("runs:list", args=["web"]) if page == "list" else reverse("dashboards:jobs")
    for sort, want in {
        "": [3, 2, 1, 0], "job": [0, 1, 2, 3], "gestartet": [0, 1, 2, 3], "-gestartet": [3, 2, 1, 0],
        "template": [2, 3, 0, 1], "-template": [1, 3, 0, 2],
        "dauer": [1, 3, 0, 2], "-dauer": [3, 0, 1, 2],  # ohne Dauer immer am Ende, sonst das Neueste zuerst
        "hosts": [0, 3, 1, 2], "-hosts": [1, 3, 0, 2], "status": [1, 2, 3, 0],
        "von": [3, 2, 1, 0], "-von": [3, 2, 1, 0],
        # nicht erlaubt: wie ohne Sortierung
        "project__name": [3, 2, 1, 0], "--dauer": [3, 2, 1, 0], "launch_secret": [3, 2, 1, 0], "?": [3, 2, 1, 0],
    }.items():  # fmt: skip
        assert order(client, f"{url}?sort={sort}", runs) == want, sort


def test_every_column_works(client, runs, tpl):  # noqa: F811
    WorkflowRun.objects.bulk_create(WorkflowRun(project=tpl.project, workflow_name=f"W{i}") for i in range(3))
    pages = [
        (reverse("runs:list", args=["web"]) + "?", COLUMNS, "runs"),
        (reverse("dashboards:jobs") + "?", SORT, "runs"),
        (reverse("hosts:detail", args=["web"]) + "?name=h0&", RESULT_COLUMNS, "results"),
        (reverse("workflows:list", args=["web"]) + "?", RUN_COLUMNS, "wruns"),
    ]
    for url, columns, key in pages:
        for name in columns:
            for sign in ("", "-"):
                r = client.get(f"{url}sort={sign}{name}")
                assert len(r.context[key]) >= 3, (url, name)
                assert r.content.decode().count("aria-sort=") == 1, (url, name)


def test_links_keep_filters(client, runs):
    html = client.get(
        reverse("runs:list", args=["web"]) + "?status=alle&zeitraum=immer&uq=own&sort=-dauer"
    ).content.decode()
    assert 'aria-sort="descending"><a class="th-sort is-down" href="?zeitraum=immer&amp;uq=own&amp;sort=dauer">' in html
    assert 'href="?status=fehler&amp;zeitraum=immer&amp;uq=own&amp;sort=-dauer"' in html
    assert '<input type="hidden" name="sort" value="-dauer">' in html
    html = client.get(reverse("dashboards:jobs") + "?mode=run&sort=dauer&format=x").content.decode()
    assert 'aria-sort="ascending"><a class="th-sort" href="?mode=run">' in html  # dritter Klick: ursprünglich
    assert 'href="?mode=run&amp;sort=-job"' in html


def test_cycle():
    columns = {"dauer": ("x", True), "name": ("x", False)}

    def link(value, name):
        return sorting.Sorting(columns, QueryDict(f"q=a&sort={value}"), base="q=a").link(name)

    assert [link(v, "dauer") for v in ("", "-dauer", "dauer")] == ["?q=a&sort=-dauer", "?q=a&sort=dauer", "?q=a"]
    assert [link(v, "name") for v in ("", "name", "-name")] == ["?q=a&sort=name", "?q=a&sort=-name", "?q=a"]
    assert link("-dauer", "name") == "?q=a&sort=name"


def test_short_lists_are_not_sortable(client, runs):
    html = client.get(reverse("runs:list", args=["web"]) + "?tq=web10&sort=dauer").content.decode()
    assert "web10" in html and "th-sort" not in html


def test_saved_filter_keeps_sorting(client, runs):
    save = reverse("runs:filter_save", args=["web"])
    client.post(save, {"name": "Langsame", "query": "status=erfolgreich&sort=-dauer"})
    client.post(save, {"name": "Nur sortiert", "query": "sort=template"})
    client.post(save, {"name": "Unsinn", "query": "status=fehler&sort=password"})
    client.post(save, {"name": "Leer", "query": "sort=password"})
    saved = dict(SavedFilter.objects.values_list("name", "query"))
    assert saved == {
        "Langsame": "status=erfolgreich&sort=-dauer", "Nur sortiert": "sort=template", "Unsinn": "status=fehler",
    }  # fmt: skip
    r = client.get(reverse("runs:list", args=["web"]) + "?" + saved["Langsame"])
    assert [s["name"] for s in r.context["saved"] if s["on"]] == ["Langsame"] and not r.context["may_save"]


def test_sorts_before_cutting(client, runs, monkeypatch):
    monkeypatch.setattr("runs.listing.PAGE", 1)
    url = reverse("runs:list", args=["web"])
    assert order(client, url + "?sort=dauer", runs) == [1]
    assert "in dieser Sortierung" in client.get(url + "?sort=dauer").content.decode()
    assert "die neuesten" in client.get(url).content.decode()


def test_hosts(client, runs, tpl):  # noqa: F811
    run = Run.objects.create(
        project=tpl.project, template_name="T", mode="run", status="failed", finished_at=timezone.now()
    )
    run.stats = {"h10": {"failed": 1}, "h2": {"changed": 1}}
    run.save()
    store(run)
    url = reverse("hosts:list", args=["web"])

    def hosts(sort):
        return [h["host"] for h in client.get(f"{url}?sort={sort}").context["hosts"]]

    assert hosts("") == hosts("evil") == hosts("ergebnis") == ["h10", "h2", "h0", "h1"]
    assert hosts("host") == ["h0", "h1", "h2", "h10"] and hosts("-host") == ["h10", "h2", "h1", "h0"]
    assert hosts("-jobs") == ["h0", "h2", "h1", "h10"]
    html = client.get(url + "?zustand=alle&q=h&sort=host").content.decode()
    assert 'href="?zustand=alle&amp;q=h&amp;sort=-host"' in html and 'name="sort" value="host"' in html


def test_audit(client, tpl):  # noqa: F811
    get_user_model().objects.create_superuser(username="admin", password=PW)
    client.login(username="admin", password=PW)
    for action, target in (("x.b", "10"), ("x.a", "9"), ("x.c", ""), ("x.d", "web10"), ("x.e", "web9")):
        record(action, project=tpl.project if target else None, target=target)
    url = reverse("audit:list") + "?aktion=x."

    def targets(sort):
        return [e.target for e in client.get(f"{url}&sort={sort}").context["events"]]

    assert targets("ziel") == ["9", "10", "web9", "web10", ""] and targets("-ziel") == ["web10", "web9", "10", "9", ""]
    assert targets("aktion") == ["9", "10", "", "web10", "web9"]
    assert targets("-projekt")[-1] == targets("projekt")[-1] == ""
    assert targets("data") == targets("") == ["web9", "web10", "", "9", "10"]
    html = client.get(f"{url}&sort=ziel").content.decode()
    assert 'href="?aktion=x.&amp;sort=-ziel"' in html and "?aktion=x.&amp;format=csv" in html
    for name in ("zeitpunkt", "benutzer", "ip"):
        assert len(targets(name)) == 5
    # Im Projekt gibt es keine Spalte «Projekt»
    r = client.get(reverse("audit:project", args=["web"]) + "?sort=projekt")
    assert r.status_code == 200 and r.context["sorting"].value == ""
