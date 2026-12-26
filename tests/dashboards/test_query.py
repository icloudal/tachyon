"""Chart builder: values, groups and combinations that do not fit"""

import json
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from dashboards import query
from dashboards.catalog import PRESETS
from dashboards.models import Dashboard
from hosts.models import store
from runs.models import Run
from tests.runs.conftest import make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401
from ui import timerange

pytestmark = pytest.mark.django_db


def job(tpl, name="T", status="success", seconds=60, wait=0, ago=timedelta(hours=1), stats=None, **kw):  # noqa: F811
    start = timezone.now() - ago
    run = Run.objects.create(
        project=tpl.project, template=tpl, template_name=name, mode=kw.pop("mode", "run"), status=status,
        started_at=start + timedelta(seconds=wait), finished_at=start + timedelta(seconds=wait + seconds),
        stats=stats or {}, **kw,
    )  # fmt: skip
    Run.objects.filter(pk=run.pk).update(created_at=start)
    run.refresh_from_db()
    store(run)
    return run


def chart(tpl, period="7", **opts):  # noqa: F811
    rng = timerange.resolve({"period": period})[0]
    return query.build([tpl.project], rng, query.clean_opts(opts))["c"]


def test_ranking_rate_average_and_top(tpl):  # noqa: F811
    for i, (ok, bad) in enumerate(((1, 3), (4, 0), (1, 1), (1, 0))):
        for n in range(ok + bad):
            job(tpl, f"T{i}", "success" if n < ok else "failed", seconds=60 * (i + 1))
    c = chart(tpl, visual="ranking", metric="rate", group="template")
    assert [(r["name"], r["value"]) for r in c["rows"]] == [
        ("T1", "100 %"),
        ("T3", "100 %"),
        ("T2", "50 %"),
        ("T0", "25 %"),
    ]
    c = chart(tpl, visual="ranking", metric="failed", group="template", top=3)
    assert c["rows"][0]["value"] == "3" and c["rows"][0]["w"] == "100.00" and c["more"] == 1
    assert chart(tpl, visual="number", metric="avg")["value"] == "2:00"
    assert chart(tpl, visual="number", metric="jobs", template="t1")["value"] == "4"
    assert chart(tpl, visual="number", metric="jobs", status="failed")["value"] == "4"


def test_time_series_stacks_and_rest(tpl):  # noqa: F811
    for i in range(5):
        for _n in range(5 - i):
            job(tpl, f"T{i}", ago=timedelta(days=2))
    c = chart(tpl, visual="bars", metric="jobs", group="template", top=3)
    assert [item["name"] for item in c["legend"]] == ["T0", "T1", "T2", "Others"]
    assert c["legend"][-1]["value"] == "3" and len(c["bars"]) == 4
    # The bars of a day are on top of each other without gaps and stay in the drawing area
    assert sum(float(b["h"]) for b in c["bars"]) == pytest.approx(93.75, abs=0.1) and c["ticks"][-1]["text"] == "16"
    assert min(float(b["y"]) for b in c["bars"]) == pytest.approx(6.25, abs=0.1)
    assert "T0: 5" in "".join(col["tip"] for col in c["cols"])


def test_line_skips_days_without_value_and_weekly_average_is_weighted(tpl):  # noqa: F811
    job(tpl, seconds=10, ago=timedelta(days=3))
    c = chart(tpl, visual="line", metric="avg")
    assert len(c["paths"]) == 1 and len(c["paths"][0]["dots"]) == 1
    day = timezone.localtime().replace(hour=12) - timedelta(days=30)
    base = timezone.now() - day
    for sec, ago in ((10, base), (10, base), (100, base + timedelta(days=1))):
        job(tpl, seconds=sec, ago=ago)
    rng = timerange.resolve(
        {"period": "custom", "from": f"{timezone.localdate() - timedelta(days=200)}", "to": f"{timezone.localdate()}"}
    )[0]
    assert rng.bucket == "week"
    c = query.build([tpl.project], rng, query.clean_opts({"visual": "line", "metric": "avg", "template": "T"}))["c"]
    tips = [col["tip"].split("\n")[1].rpartition(": ")[2] for col in c["cols"]]
    assert "40 s" in tips or ("10 s" in tips and "1:40" in tips)  # same or two neighboring weeks


@pytest.mark.parametrize("curve", ["smooth", "linear", "step"])
def test_edge_of_a_layer_only_where_it_has_a_height(tpl, curve):  # noqa: F811
    job(tpl, "A", ago=timedelta(days=6))
    job(tpl, "A", ago=timedelta(days=1))
    job(tpl, "B", ago=timedelta(days=3))
    paths = chart(tpl, visual="area", metric="jobs", group="template", curve=curve)["paths"]
    # Two separate hills are two pieces, one hill is one piece; the empty days in between draw nothing
    assert sorted(p["line"].count("M") for p in paths) == [1, 2]
    assert all(p["area"].endswith("Z") for p in paths)
    # A single area keeps its line over the whole width
    (single,) = chart(tpl, visual="area", metric="jobs", curve=curve)["paths"]
    assert single["line"].count("M") == 1 and single["area"].startswith(single["line"])


def test_status_donut_heatmap_timeline_wait_and_hosts(tpl):  # noqa: F811
    job(tpl, "A", wait=30, stats={"h1": {"ok": 1, "changed": 1}, "h2": {"ok": 1}})
    job(tpl, "A", "failed", wait=90, stats={"h1": {"failed": 1}, "h2": {"ok": 1, "changed": 2}})
    donut = chart(tpl, visual="donut", metric="jobs", group="status")
    assert [(x["cls"], x["value"], x["share"]) for x in donut["legend"]] == [
        ("st-success", "1", "50 %"),
        ("st-failed", "1", "50 %"),
    ]
    assert chart(tpl, visual="number", metric="wait")["value"] == "1:00"
    failed = chart(tpl, visual="ranking", metric="failed", group="host")
    assert {r["name"]: r["value"] for r in failed["rows"]} == {"h1": "1"}
    changed = chart(tpl, visual="ranking", metric="changed", group="template")
    assert changed["rows"][0]["value"] == "2"
    assert chart(tpl, visual="number", metric="jobs", host="h2")["value"] == "2"
    cells = [c for r in chart(tpl, visual="heatmap", metric="jobs")["rows"] for c in r["cells"]]
    assert len(cells) == 168 and sum(c["cls"] == "heat-5" for c in cells) == 1
    states = [c["cls"] for c in chart(tpl, visual="timeline", group="template")["rows"][0]["cells"]]
    assert states.count("tl-mixed") == 1 and len(states) == 7


def test_thresholds_and_delta(tpl):  # noqa: F811
    job(tpl, status="failed")
    job(tpl, status="failed")
    job(tpl, ago=timedelta(days=9), status="failed")
    n = chart(tpl, visual="number", metric="failed", warn=1, crit=2)
    assert n["tone"] == "bad" and n["delta"] == {"text": "+1", "cls": "is-bad"}
    assert chart(tpl, visual="number", metric="failed", warn=2, crit=5)["tone"] == "warn"
    assert chart(tpl, visual="gauge", metric="rate", warn=80, crit=50)["tone"] == "bad"
    assert chart(tpl, visual="number", metric="avg", warn="2,5")["tone"] == "good"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, {"visual": "bars", "metric": "jobs"}),
        ({"visual": "evil", "metric": [], "group": "password", "top": "999", "warn": "nan", "crit": "-1"},
         {"visual": "bars", "metric": "jobs", "group": "", "top": 5, "warn": None, "crit": None}),
        ({"visual": "donut", "metric": "rate"}, {"visual": "ranking", "group": "template"}),
        ({"visual": "bars", "metric": "avg", "group": "project"}, {"visual": "line"}),
        ({"visual": "line", "metric": "rate", "group": "status"}, {"metric": "jobs"}),
        ({"visual": "heatmap", "group": "host"}, {"group": ""}),
        ({"visual": "line", "group": "host", "top": 15}, {"top": 7}),
    ],
)  # fmt: skip
def test_unsuitable_combinations(raw, expected):
    out = query.clean_opts(raw)
    assert {k: out[k] for k in expected} == expected
    assert query.clean_opts(out) == out


def test_all_combinations_render(client, tpl):  # noqa: F811
    from tests.runs.conftest import PW

    client.login(username="owner", password=PW)
    job(tpl, stats={"h1": {"ok": 1, "changed": 1}})
    job(tpl, "B", "failed", created_by=None)
    url = reverse("dashboards:widget")
    for visual in query.VISUALS:
        for metric in query.METRICS:
            for group in query.GROUPS:
                opts = json.dumps({"visual": visual, "metric": metric, "group": group})
                r = client.post(url, {"type": "chart", "opts": opts, "period": "24h"})
                html = r.content.decode()
                assert r.status_code == 200 and "nan" not in html and 'style="' not in html
    for period in ("24h", "7", "90"):
        items = [{"type": "chart", "w": p.w, "h": p.h, "opts": p.opts, "period": period} for p in PRESETS]
        for part in (items[:20], items[20:]):
            Dashboard.objects.all().delete()
            client.post(reverse("dashboards:save_new"), {"name": "P", "layout": json.dumps(part), "refresh": "0"})
            assert client.get(reverse("dashboards:show", args=[Dashboard.objects.get().pk])).status_code == 200


def test_names_are_escaped(client, tpl):  # noqa: F811
    from tests.runs.conftest import PW

    client.login(username="owner", password=PW)
    job(tpl, '"><script>alert(1)</script>')
    for visual in query.VISUALS:
        opts = json.dumps({"visual": visual, "group": "template"})
        html = client.post(reverse("dashboards:widget"), {"type": "chart", "opts": opts}).content.decode()
        assert "<script>" not in html


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (3, "count", 4),
        (7, "count", 8),
        (15, "count", 16),
        (550, "count", 600),
        (1700, "count", 2000),
        (70, "time", 120),
        (1, "percent", 100),
    ],
)
def test_axis_maximum(value, unit, expected):
    assert query.nice_max(value, unit) == expected


def test_style_options_only_known_values(tpl):  # noqa: F811
    bad = query.clean_opts({"visual": "line", "color": "99", "curve": "x", "width": '1"', "fill": "50", "legend": 3})
    assert [bad[k] for k in ("color", "curve", "width", "fill", "legend")] == ["", "smooth", "2", "", "bottom"]
    for days in (1, 2, 3):
        job(tpl, ago=timedelta(days=days))
    rng = timerange.resolve({"period": "7"})[0]

    def line(**style):
        return query.build([tpl.project], rng, query.clean_opts({"visual": "line", **style}))["c"]["paths"][0]

    assert " C" in line()["line"] and " L" in line(curve="linear")["line"] and " V" in line(curve="step")["line"]
    assert line(points="on")["dots"] and not line(points="off")["dots"]


def test_many_groups_are_bounded_and_sums_stay_right(tpl, django_assert_max_num_queries):  # noqa: F811
    from collections import Counter

    for i in range(40):
        job(tpl, f"T{i:02d}", stats={f"h{i % 25}": {"ok": 1}, "h0": {"ok": 1}})
    rng = timerange.resolve({"period": "7"})[0]
    for visual, group in (("bars", "template"), ("line", "host"), ("bars", "user")):
        opts = query.clean_opts({"visual": visual, "group": group, "top": 5})
        with django_assert_max_num_queries(3):
            c = query.build([tpl.project], rng, opts)["c"]
        whole = query.Query([tpl.project], rng, opts).total().n
        assert sum(sum(row[1:]) for row in c["data"]["rows"]) == whole  # "Others" lacks nothing
        assert len(c["legend"]) <= 6
    with django_assert_max_num_queries(2):
        c = query.build([tpl.project], rng, query.clean_opts({"visual": "timeline", "group": "host", "top": 20}))["c"]
    assert len(c["rows"]) == 20 and c["more"] == 5
    ranked = query.build([tpl.project], rng, query.clean_opts({"visual": "ranking", "group": "template", "top": 50}))[
        "c"
    ]
    assert Counter(r["value"] for r in ranked["rows"]) == {"1": 40}


def test_looks_and_colors_vary_within_a_dashboard():
    """Equal chart types alternate, a chosen style stays; failures are always red"""
    from dashboards.widgets import Builder

    b = Builder(None, None)
    auto = query.clean_opts({"visual": "number"})
    assert [b._look(auto) for _n in range(4)] == ["1", "2", "3", "1"]
    assert b._look({**auto, "look": "2"}) == "2"
    assert b._look(query.clean_opts({"visual": "donut", "look": "3"})) == "2"


def test_automatic_colors_do_not_repeat():
    def chart(**opts):
        return "chart", query.clean_opts({"visual": "bars", **opts})

    got = query.auto_colors([chart() for _n in range(15)], "3")
    assert got[0] == "3" and set(got) == set(query.COLORS) == set(query.AUTO_COLORS)
    # chosen colors do not come a second time; failures are red only once
    mix = [chart(color="1"), chart(metric="failed"), chart(metric="failed"), ("slow", {}), ("note", {}), ("fix", {})]
    assert query.auto_colors(mix) == ["", "bad", "2", "6", "", ""]
    # where colors mean a status there are none
    fixed = [chart(group="status"), chart(visual="timeline"), chart(visual="table")]
    assert query.auto_colors(fixed) == ["", "", ""]


def test_number_more():
    rows = query._number_more([(3, "Mo"), (None, "Di"), (9, "Mi")], 4, "count")
    assert [(r["value"], r["at"]) for r in rows] == [("4", ""), ("9", "Mi"), ("3", "Mo"), ("6", "")]
    assert len(query._number_more([], None, "count")) == 1


def test_every_color_has_its_style():
    """New colors need entries in Python, model and CSS (light, dark twice, select field)"""
    from pathlib import Path

    from dashboards.models import Dashboard

    css = Path("static/css/tachyon.css").read_text(encoding="utf-8")
    assert [k for k, _name in Dashboard.COLORS] == list(query.COLORS)
    for key in query.COLORS:
        assert css.count(f"--q{key}: #") == 3 and f".col-{key} {{" in css and f".pick-color-{key} {{" in css, key
        assert query.clean_opts({"visual": "line", "color": key})["color"] == key


def test_a_chosen_color_wins_until_a_threshold_is_reached():
    opts = query.clean_opts({"visual": "gauge", "metric": "rate", "color": "3"})
    assert query._tone(76, opts, "percent") == ""
    assert query._tone(40, {**opts, "crit": 50}, "percent") == "bad"
    assert query._tone(76, {**opts, "crit": 50}, "percent") == ""
    assert query._tone(76, {**opts, "crit": 50, "color": ""}, "percent") == "good"


def test_color_for_supplied_widgets():
    from dashboards.widgets import clean_widget

    assert clean_widget({"type": "note", "opts": {"color": "7", "legend": "right"}})["opts"] == {"color": "7"}
    for raw in ({"type": "note", "opts": {"color": "99"}}, {"type": "note"}, {"type": "fix", "opts": {"color": "7"}}):
        assert clean_widget(raw)["opts"] == {}


def test_places_are_kept_when_they_fit():
    import json

    from dashboards.widgets import clean_layout

    def layout(*places):
        return clean_layout(
            json.dumps([{"type": "note", "w": 4, "h": 4, "text": str(p), "x": p[0], "y": p[1]} for p in places])
        )

    assert [(w["x"], w["y"]) for w in layout((4, 4), (8, 0), (4, 0))] == [(4, 0), (8, 0), (4, 4)]
    # covered, too far right or without a value: the page arranges them itself, the order stays
    for bad in (((0, 0), (2, 2)), ((0, 0), (22, 0)), ((0, 0), ("", "")), ((0, 0), (-1, 4))):
        got = layout(*bad)
        assert [(w["x"], w["y"]) for w in got] == [(None, None)] * 2 and got[0]["text"] == str(bad[0])
