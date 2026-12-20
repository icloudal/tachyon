"""Hosts-Ansicht: letztes Ergebnis pro Host und Verlauf über alle Jobs"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from api.models import ApiToken
from hosts.models import HostResult, rows_from_run
from projects.models import Membership, Project, Role
from runs.executors import finalize
from runs.models import Run

from .conftest import PW

STATS_A = {
    "w1": {"ok": 3, "changed": 1, "unreachable": 0, "failed": 0},
    "w2": {"ok": 1, "changed": 0, "unreachable": 1, "failed": 0},
}
STATS_B = {"w1": {"ok": 2, "changed": 0, "unreachable": 0, "failed": 1, "skipped": 2}}


def make_run(project, stats, minutes_ago=0, **kw):
    run = Run.objects.create(project=project, template_name=kw.pop("name", "Patch"), mode=kw.pop("mode", "run"), **kw)
    finalize(run, {"exit": 0, "stats": stats})
    if minutes_ago:
        t = timezone.now() - timedelta(minutes=minutes_ago)
        Run.objects.filter(pk=run.pk).update(finished_at=t)
        HostResult.objects.filter(run=run).update(finished_at=t)
    return run


@pytest.fixture
def setup(project, make_user):
    guest = make_user("guest")
    Membership.objects.create(project=project, user=guest, role=Role.GUEST)
    make_user("fremd")
    old = make_run(project, STATS_A, minutes_ago=60)
    new = make_run(project, STATS_B, name="Check", mode="check")
    return old, new


def test_finalize_stores_one_row_per_host(setup):
    old, new = setup
    rows = {(r.run_id, r.host): r for r in HostResult.objects.all()}
    assert len(rows) == 3
    assert rows[(old.pk, "w1")].state == "changed" and rows[(old.pk, "w1")].changed == 1
    assert rows[(old.pk, "w2")].state == "unreachable"
    r = rows[(new.pk, "w1")]
    assert r.state == "failed" and r.skipped == 2 and r.project_id == new.project_id and r.mode == "check"


def test_finalize_twice_does_not_duplicate(setup):
    old, _ = setup
    finalize(old, {"exit": 0, "stats": STATS_A})
    assert HostResult.objects.filter(run=old).count() == 2


def test_rows_from_run_ignores_bad_entries(project):
    run = Run.objects.create(project=project, template_name="x", mode="run", status="success")
    run.stats = {"ok": {"ok": 1}, "": {"ok": 1}, "kaputt": "nix", "x" * 300: {"ok": 1}}
    assert [r.host for r in rows_from_run(run)] == ["ok"]


def test_host_list_shows_latest_state(client, setup):
    client.login(username="guest", password=PW)
    r = client.get(reverse("hosts:list", args=["web"]))
    assert r.status_code == 200
    hosts = {h["host"]: h for h in r.context["hosts"]}
    assert set(hosts) == {"w1", "w2"}
    assert hosts["w1"]["state"] == "failed" and hosts["w1"]["runs"] == 2
    assert hosts["w2"]["state"] == "unreachable"
    html = r.content.decode()
    assert reverse("hosts:detail", args=["web"]) + "?name=w1" in html


@pytest.mark.parametrize(
    ("query", "expected"),
    [("zustand=failed", {"w1"}), ("zustand=unreachable", {"w2"}), ("q=W2", {"w2"}), ("zustand=ok", set())],
)
def test_host_list_filter(client, setup, query, expected):
    client.login(username="guest", password=PW)
    r = client.get(reverse("hosts:list", args=["web"]) + "?" + query)
    assert {h["host"] for h in r.context["hosts"]} == expected


def test_host_list_only_own_project(client, setup, make_user):
    other = Project.objects.create(name="Geheim", slug="geheim")
    make_run(other, {"geheim01": {"ok": 1, "changed": 0, "unreachable": 0, "failed": 0}})
    client.login(username="guest", password=PW)
    r = client.get(reverse("hosts:list", args=["web"]))
    assert "geheim01" not in r.content.decode()
    client.login(username="fremd", password=PW)
    assert client.get(reverse("hosts:list", args=["web"])).status_code == 404


def test_host_detail_history(client, setup):
    old, new = setup
    client.login(username="guest", password=PW)
    r = client.get(reverse("hosts:detail", args=["web"]), {"name": "w1"})
    assert r.status_code == 200
    assert [x.run_id for x in r.context["results"]] == [new.pk, old.pk]
    html = r.content.decode()
    assert reverse("runs:detail", args=["web", new.pk]) in html
    assert client.get(reverse("hosts:detail", args=["web"]), {"name": "nix"}).status_code == 404
    assert client.get(reverse("hosts:detail", args=["web"])).status_code == 404


def test_run_detail_lists_hosts(client, setup):
    old, _ = setup
    client.login(username="guest", password=PW)
    html = client.get(reverse("runs:detail", args=["web", old.pk])).content.decode()
    assert 'id="run-hosts"' in html
    assert reverse("hosts:detail", args=["web"]) + "?name=w2" in html


def test_deleting_run_removes_rows(setup):
    old, _ = setup
    old.delete()
    assert set(HostResult.objects.values_list("host", flat=True)) == {"w1"}


def test_api_hosts(client, setup):
    _, raw = ApiToken.issue(Membership.objects.get(role=Role.GUEST).user, name="ci")
    r = client.get(reverse("api:hosts", args=["web"]), HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert r.status_code == 200
    data = {h["host"]: h for h in r.json()["hosts"]}
    assert data["w1"]["state"] == "failed" and data["w1"]["last_run"] == setup[1].pk
    assert data["w2"]["state"] == "unreachable"
    r = client.get(reverse("api:hosts", args=["web"]) + "?state=bogus", HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert r.status_code == 400


def test_backfill_migration_adds_missing_rows(setup):
    import importlib

    from django.apps import apps

    backfill = importlib.import_module("hosts.migrations.0002_backfill").backfill
    HostResult.objects.all().delete()
    backfill(apps, None)
    backfill(apps, None)  # zweimal ausführen schadet nicht
    assert HostResult.objects.count() == 3
    assert HostResult.objects.get(host="w2").state == "unreachable"


def test_api_host_facts(client, setup):
    from hosts.models import HostFacts

    old, _ = setup
    HostFacts.objects.create(project=old.project, host="w1", facts={"ansible_kernel": "6.12"}, run=old)
    _, raw = ApiToken.issue(Membership.objects.get(role=Role.GUEST).user, name="ci")
    url = reverse("api:host_facts", args=["web"])
    r = client.get(url + "?name=w1", HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert r.status_code == 200
    assert r.json()["facts"] == {"ansible_kernel": "6.12"} and r.json()["run"] == old.pk
    assert client.get(url + "?name=w9", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code == 404
