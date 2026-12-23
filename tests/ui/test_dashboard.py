from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from dashboards.models import Dashboard, HomeDashboard
from dashboards.widgets import clean_widget
from hosts.models import store
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository
from runs.models import Run, RunLine
from ui import dashboard, timerange

PW = "Sehr-sicheres-Passwort-42"
S = Run.Status


@pytest.fixture
def env(client, db):
    u = get_user_model().objects.create_user(username="ana", password=PW)
    p = Project.objects.create(name="Webserver", slug="web")
    Membership.objects.create(project=p, user=u, role=Role.RUNNER)
    repo = Repository.objects.create(project=p, name="r", url="https://git.example.org/a.git", branch="main")
    inv = Inventory.objects.create(project=p, name="i", kind=Inventory.Kind.STATIC, content="h1\n")
    a = Template.objects.create(project=p, name="A", repository=repo, playbook="a.yml", inventory=inv)
    b = Template.objects.create(project=p, name="B", repository=repo, playbook="b.yml", inventory=inv)
    # Startseite mit den Widgets, die hier geprüft werden
    layout = [clean_widget({"type": t}) for t in ("overview", "trend", "fix")]
    HomeDashboard.objects.create(user=u, board=Dashboard.objects.create(user=u, name="Start", layout=layout))
    client.login(username="ana", password=PW)
    return {"user": u, "project": p, "a": a, "b": b}


def run(env, status, tpl="a", ago=timedelta(hours=1), stats=None):
    t = env[tpl] if tpl else None
    r = Run.objects.create(
        project=env["project"],
        template=t,
        template_name=t.name if t else "x",
        mode="run",
        status=status,
        stats=stats or {},
    )
    Run.objects.filter(pk=r.pk).update(created_at=timezone.now() - ago)
    r.refresh_from_db()
    store(r)
    return r


def build(env, days=30):
    now = timezone.now()
    rng, _ = timerange.resolve({"zeitraum": str(days)}, now)
    return dashboard.build(Run.objects.filter(project=env["project"]), rng)


def test_rate_counts_and_ignores_canceled(env):
    for _ in range(3):
        run(env, S.SUCCESS)
    run(env, S.FAILED)
    run(env, S.ERROR)
    run(env, S.CANCELED)
    run(env, S.RUNNING)
    d = build(env)
    assert d["rate"] == 60 and d["scored"] == 5
    assert d["counts"] == {"success": 3, "failed": 1, "error": 1, "canceled": 1, "running": 1, "queued": 0}


def test_no_finished_jobs_means_no_rate(env):
    run(env, S.RUNNING)
    assert build(env)["rate"] is None


def test_period_limits_window(env):
    run(env, S.FAILED, ago=timedelta(days=10))
    run(env, S.SUCCESS)
    assert build(env, 7)["counts"]["failed"] == 0
    assert build(env, 30)["counts"]["failed"] == 1


def test_delta_against_previous_period(env):
    run(env, S.FAILED, ago=timedelta(days=9))
    for _ in range(3):
        run(env, S.FAILED, ago=timedelta(days=1))
    assert build(env, 7)["delta_failures"] == 2


def test_fixed_and_fix_first(env):
    run(env, S.FAILED, "a", ago=timedelta(hours=5))
    run(env, S.SUCCESS, "a", ago=timedelta(hours=2))
    failed_b = run(env, S.FAILED, "b", ago=timedelta(hours=1))
    RunLine.objects.create(run=failed_b, n=1, text="fatal: [h1]: UNREACHABLE! => Host key verification failed.")
    d = build(env)
    assert d["fixed"] == 1
    assert [r.pk for r in d["fix_first"]] == [failed_b.pk]
    assert "SSH-Host-Key" in d["fix_first"][0].hint


def test_trend_line_skips_empty_days(env):
    run(env, S.SUCCESS, ago=timedelta(days=3))
    run(env, S.FAILED, ago=timedelta(days=3))
    run(env, S.SUCCESS, ago=timedelta(minutes=5))
    t = build(env, 14)["trend"]
    assert len(t["cols"]) == 14
    assert [p["rate"] for p in t["points"]] == [50, 100]
    assert t["points"][-1]["last"] and not t["points"][0]["last"]
    assert t["points"][0]["tone"] == "warn"
    assert t["line"].startswith("M") and " C" in t["line"] and t["area"].endswith("Z")
    assert sum(1 for c in t["cols"] if c["axis"]) <= 12 and t["cols"][-1]["axis"] == "Heute"
    assert "50% von 2 Jobs" in t["cols"][-4]["tip"] and "keine Jobs" in t["cols"][0]["tip"]


def test_trend_24h_is_hourly(env):
    run(env, S.SUCCESS, ago=timedelta(minutes=5))
    t = build(env, "24h")["trend"]
    assert len(t["cols"]) == 24 and len(t["points"]) == 1 and t["area"] == ""
    assert t["cols"][-1]["axis"] == "Jetzt"


def test_trend_without_jobs_is_empty(env):
    t = build(env, 7)["trend"]
    assert t["points"] == [] and t["line"] == ""


def test_hosts_affected(env):
    run(env, S.SUCCESS, stats={"web1": {"ok": 2}, "web2": {"ok": 1}})
    run(env, S.FAILED, stats={"web2": {"failed": 1}, "web3": {"unreachable": 1}, "web4": {"ok": 1}})
    run(env, S.FAILED, stats={"web2": {"failed": 1}})
    assert build(env)["hosts"] == 2


def test_home_shows_dashboard_only_for_visible_projects(client, env):
    other = Project.objects.create(name="Geheim", slug="geheim")
    Run.objects.create(project=other, template_name="Fremd", mode="run", status=S.FAILED)
    run(env, S.SUCCESS)
    run(env, S.FAILED, "b")
    html = client.get(reverse("home")).content.decode()
    assert "Erfolgsquote" in html and "50%" in html
    assert "Zuerst beheben" in html and "Fremd" not in html
    assert 'class="donut"' in html


def test_home_period_param(client, env):
    run(env, S.FAILED, ago=timedelta(days=20))
    assert "Noch keine abgeschlossenen Jobs" in client.get(reverse("home") + "?zeitraum=7").content.decode()
    assert "Noch keine abgeschlossenen Jobs" not in client.get(reverse("home") + "?zeitraum=30").content.decode()
    assert client.get(reverse("home") + "?zeitraum=evil").status_code == 200


def test_home_custom_range_and_memory(client, env):
    run(env, S.FAILED, ago=timedelta(days=20))
    day = (timezone.localtime() - timedelta(days=20)).date().isoformat()
    html = client.get(reverse("home") + f"?zeitraum=eigen&von={day}&bis={day}").content.decode()
    assert "Noch keine abgeschlossenen Jobs" not in html and 'name="von"' in html
    # ohne Parameter bleibt der gewählte Zeitraum erhalten
    assert "Noch keine abgeschlossenen Jobs" not in client.get(reverse("home")).content.decode()
    bad = client.get(reverse("home") + "?zeitraum=eigen&von=2026-12-10&bis=2026-12-01").content.decode()
    assert "Startdatum liegt nach dem Enddatum" in bad


def test_home_without_jobs(client, env):
    html = client.get(reverse("home")).content.decode()
    assert "Noch keine abgeschlossenen Jobs" in html


def test_svg_coordinates_not_localized(client, env):
    import re

    run(env, S.SUCCESS, ago=timedelta(days=2))
    run(env, S.FAILED, ago=timedelta(minutes=5))
    html = client.get(reverse("home")).content.decode()
    coords = re.findall(r'(?:cx|cy|points|stroke-dasharray|stroke-dashoffset)="([^"]*)"', html)
    assert coords and not any(re.search(r"\d,\d+(?:\s|$)", c) and "," in c.split()[0] and "." not in c for c in coords)
    assert not re.search(r'c[xy]="\d+,\d', html)
    assert not re.search(r'stroke-dasharray="\d+,\d', html)


@pytest.mark.parametrize(
    "delta,text",
    [
        (timedelta(seconds=20), "gerade eben"),
        (timedelta(minutes=5), "vor 5 Min."),
        (timedelta(hours=4, minutes=19), "vor 4 Std."),
        (timedelta(days=1, hours=3), "vor 1 Tag"),
        (timedelta(days=3), "vor 3 Tagen"),
    ],
)
def test_ago_short(delta, text):
    from ui.templatetags.ui import ago

    assert ago(timezone.now() - delta) == text


def test_single_day_shows_hint_and_hourly_link(client, env):
    run(env, S.SUCCESS, ago=timedelta(minutes=5))
    run(env, S.FAILED, ago=timedelta(minutes=4))
    html = client.get(reverse("home") + "?zeitraum=30").content.decode()
    assert "Nur an einem Tag Jobs" in html and 'href="?zeitraum=24h"' in html
    assert len(build(env, 30)["trend"]["grid"]) == 3


def test_trend_dots_are_round_circles():
    """Punkte als Kreise mit Prozent-Koordinaten, nicht als Linien mit Länge 0 (verzerrt in Firefox und mit Zoom)"""
    from pathlib import Path

    html = (Path(__file__).resolve().parents[2] / "templates/dashboards/w/trend.html").read_text(encoding="utf-8")
    assert '<circle class="trend-dot' in html and "l0 0" not in html


def test_trend_curve_hits_points_and_never_overshoots():
    from ui.dashboard import _curve

    xy = [(0, 10), (50, 94), (100, 94), (150, 10), (400, 30), (450, 60)]
    nums = [[float(v) for v in part.split()] for part in _curve(xy)[1:].split(" C")]
    assert [tuple(n[-2:]) for n in nums] == xy
    for (_x0, y0), (_x1, y1), (_ax, a, _bx, b, _x, _y) in zip(xy, xy[1:], nums[1:], strict=False):
        assert min(y0, y1) <= a <= max(y0, y1) and min(y0, y1) <= b <= max(y0, y1)
    assert _curve([(1, 2)]) == "M1.0 2.0"


def test_list_widgets_have_project_column(client, env):
    """Listen in Widgets sind Tabellen mit Spaltentiteln, damit klar ist, was «Webserver» neben einem Host bedeutet"""
    run(env, S.FAILED, stats={"web2": {"failed": 1}})
    for kind in ("hosts", "fix", "recent"):
        html = client.post(reverse("dashboards:widget"), {"type": kind, "period": "7"}).content.decode()
        assert "<table" in html and ">Projekt</th>" in html, kind
        assert "Webserver" in html, kind
