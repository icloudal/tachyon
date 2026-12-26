"""Chart builder: metric, grouping, filters and display can be chosen freely

Every query returns sums (count, duration …) per time slice and group. The metric is only calculated from them at
the end, so averages and rates are also right for "Others" and for weeks"""

import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, fields
from math import ceil
from secrets import token_hex
from urllib.parse import urlencode

from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import ExtractHour, ExtractIsoWeekDay, TruncDay, TruncHour
from django.urls import reverse
from django.utils import timezone
from django.utils.dates import WEEKDAYS, WEEKDAYS_ABBR
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hosts.models import HostResult
from runs.models import Run
from ui import timerange
from ui.dashboard import AXIS_LABELS, _curve, _labels

S = Run.Status
VISUALS = {
    "line": gettext_lazy("Line"),
    "area": gettext_lazy("Area"),
    "bars": gettext_lazy("Bars over time"),
    "ranking": gettext_lazy("Ranking"),
    "donut": gettext_lazy("Donut"),
    "number": gettext_lazy("Single number"),
    "gauge": gettext_lazy("Gauge"),
    "heatmap": gettext_lazy("Heatmap (weekday and hour)"),
    "timeline": gettext_lazy("Status history"),
    "table": gettext_lazy("Table"),
}
# Unit, can be summed up (shares and stacks allowed), direction: 1 = more is better, -1 = less is better
METRICS = {
    "jobs": (gettext_lazy("Jobs"), "count", True, 0),
    "failed": (gettext_lazy("Failed"), "count", True, -1),
    "changed": (gettext_lazy("Hosts with changes"), "count", True, 0),
    "rate": (gettext_lazy("Success rate"), "percent", False, 1),
    "avg": (gettext_lazy("Avg. duration"), "time", False, -1),
    "max": (gettext_lazy("Duration (maximum)"), "time", False, -1),
    "sum": (gettext_lazy("Run time (total)"), "time", True, 0),
    "wait": (gettext_lazy("Waiting time before start"), "time", False, -1),
}
GROUPS = {
    "": gettext_lazy("None"),
    "status": gettext_lazy("Status"),
    "project": gettext_lazy("Project"),
    "template": gettext_lazy("Job template"),
    "inventory": gettext_lazy("Inventory"),
    "mode": gettext_lazy("Mode"),
    "user": gettext_lazy("Started by"),
    "host": gettext_lazy("Host"),
}
FIELDS = {
    "status": "status",
    "project": "project__name",
    "template": "template_name",
    "inventory": "inventory_name",
    "mode": "mode",
    "user": "created_by__username",
}
NEEDS_GROUP = {"ranking", "donut", "timeline", "table"}
IGNORES_GROUP = {"number", "gauge", "heatmap"}
TOPS = (3, 5, 7, 10, 15, 20, 30, 50)
MAX_COLORS = 7
# Look: fixed values only, they become CSS classes
COLORS = {
    "1": gettext_lazy("Teal"), "2": gettext_lazy("Orange"), "3": gettext_lazy("Blue"), "4": gettext_lazy("Yellow"),
    "5": gettext_lazy("Pink"), "6": gettext_lazy("Violet"), "7": gettext_lazy("Green"), "8": gettext_lazy("Turquoise"),
    "9": gettext_lazy("Light blue"), "10": gettext_lazy("Indigo"), "11": gettext_lazy("Magenta"),
    "12": gettext_lazy("Burgundy"), "13": gettext_lazy("Brown"), "14": gettext_lazy("Lime"),
    "15": gettext_lazy("Gray"),
}  # fmt: skip
STYLES = {
    "look": {
        "": gettext_lazy("Automatic"),
        "1": gettext_lazy("Style 1"),
        "2": gettext_lazy("Style 2"),
        "3": gettext_lazy("Style 3"),
    },
    "color": {"": gettext_lazy("Automatic"), **COLORS},
    "curve": {"smooth": gettext_lazy("Smooth"), "linear": gettext_lazy("Straight"), "step": gettext_lazy("Stepped")},
    "width": {"1": "1", "2": "2", "3": "3", "4": "4"},
    "dash": {
        "solid": gettext_lazy("Solid"),
        "dash": gettext_lazy("Dashed"),
        "dots": gettext_lazy("Dotted"),
    },
    "fill": {
        "": gettext_lazy("Automatic"),
        "0": gettext_lazy("None"),
        "15": "15 %",
        "30": "30 %",
        "60": "60 %",
        "90": "90 %",
    },
    "points": {"auto": gettext_lazy("Automatic"), "on": gettext_lazy("Always"), "off": gettext_lazy("Never")},
    "legend": {"bottom": gettext_lazy("Bottom"), "right": gettext_lazy("Right"), "off": gettext_lazy("Hide")},
}
# This many displays exist per chart type. "Automatic" alternates them within a dashboard
LOOKS = {"number": 3, "ranking": 3, "donut": 2, "gauge": 2, "timeline": 2}
# Automatic colors of a dashboard: neighboring values are far apart, the color of the dashboard comes first
AUTO_COLORS = ("1", "2", "6", "4", "3", "5", "8", "11", "13", "9", "10", "12", "14", "7", "15")
DEFAULTS = {
    "visual": "bars", "metric": "jobs", "group": "", "top": 5, "status": "", "mode": "", "template": "",
    "inventory": "", "host": "", "warn": None, "crit": None,
    "look": "", "color": "",
    "curve": "smooth", "width": "2", "dash": "solid", "fill": "", "points": "auto", "legend": "bottom",
}  # fmt: skip


def clean_opts(raw) -> dict:
    """Known values only; combinations that do not fit are replaced by the closest one"""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)

    def pick(key, allowed):
        if isinstance(raw.get(key), str) and raw[key] in allowed:
            out[key] = raw[key]

    pick("visual", VISUALS)
    pick("metric", METRICS)
    pick("group", GROUPS)
    pick("status", S.values)
    pick("mode", Run.Mode.values)
    for key, allowed in STYLES.items():
        pick(key, allowed)
    if str(raw.get("top")).isdigit() and int(raw["top"]) in TOPS:
        out["top"] = int(raw["top"])
    for key in ("template", "inventory", "host"):
        out[key] = str(raw.get(key) or "").strip()[:100]
    for key in ("warn", "crit"):
        try:
            value = float(str(raw.get(key)).replace(",", "."))
        except ValueError:
            continue
        if 0 <= value < 1e9:
            out[key] = value
    if out["visual"] in NEEDS_GROUP and not out["group"]:
        out["group"] = "template"
    if out["visual"] in IGNORES_GROUP:
        out["group"] = ""
    if out["visual"] == "donut" and raw.get("legend") not in STYLES["legend"]:
        out["legend"] = "right"
    if out["visual"] == "timeline" and out["group"] == "status":
        out["group"] = "template"
    additive = METRICS[out["metric"]][2]
    if not additive and out["visual"] == "donut":
        out["visual"] = "ranking"
    if not additive and out["visual"] in ("bars", "area") and out["group"]:
        out["visual"] = "line"
    if out["group"] == "status" and out["metric"] in ("rate", "failed"):
        out["metric"] = "jobs"
    if out["visual"] in ("line", "area", "bars", "donut"):
        out["top"] = min(out["top"], MAX_COLORS)
    return out


def takes_color(opts: dict) -> bool:
    """Whether a color has an effect: for status, timeline and table every color already has a meaning"""
    return opts.get("visual") not in (None, "timeline", "table") and opts.get("group") != "status"


def auto_rule(kind: str, opts: dict) -> str:
    """ "1": next free color, "bad": red if none is red yet, "": no automatic color"""
    if opts.get("color") or not (kind == "slow" or takes_color(opts)):
        return ""
    if opts.get("visual") == "gauge" and opts.get("metric") == "rate":
        return ""  # green, yellow or red depending on the rate
    return "bad" if opts.get("metric") == "failed" and not opts.get("group") else "1"


def auto_colors(widgets: list[tuple[str, dict]], lead: str = "1") -> list[str]:
    """Color per widget ("" = none automatically). Each one only comes again when all have been used. Only the first
    widget about failures is red, otherwise a dashboard about failures would have a single color"""
    taken = {o["color"] for _type, o in widgets if o.get("color")}
    order = [lead, *(c for c in AUTO_COLORS if c != lead)]
    free = [c for c in order if c not in taken] or order
    out, used, red = [], 0, False
    for kind, opts in widgets:
        rule = auto_rule(kind, opts)
        if rule == "bad" and not red:
            red = True
            out.append("bad")
        elif rule:
            out.append(free[used % len(free)])
            used += 1
        else:
            out.append("")
    return out


def title(opts: dict) -> str:
    metric = str(METRICS[opts["metric"]][0])
    if opts["visual"] == "timeline":
        metric = str(VISUALS["timeline"])
    elif opts["visual"] == "table":
        metric = str(_("Key figures"))
    elif opts["visual"] == "heatmap":
        metric = f"{metric} · " + _("Weekday and hour")
    return f"{metric} · {GROUPS[opts['group']]}" if opts["group"] else metric


@dataclass
class Parts:
    n: int = 0
    ok: int = 0
    bad: int = 0
    changed: int = 0
    dur: float = 0
    dur_n: int = 0
    longest: float = 0
    wait: float = 0
    wait_n: int = 0

    def add(self, other: "Parts") -> None:
        for f in fields(self):
            a, b = getattr(self, f.name), getattr(other, f.name)
            setattr(self, f.name, max(a, b) if f.name == "longest" else a + b)

    def value(self, metric: str):
        if metric in ("jobs", "failed", "changed"):
            return {"jobs": self.n, "failed": self.bad, "changed": self.changed}[metric]
        if metric == "rate":
            scored = self.ok + self.bad
            return 100 * self.ok / scored if scored else None
        if metric == "avg":
            return self.dur / self.dur_n if self.dur_n else None
        if metric == "wait":
            return self.wait / self.wait_n if self.wait_n else None
        return {"max": self.longest or None, "sum": self.dur}[metric]


def _seconds(value) -> float:
    return value.total_seconds() if value else 0.0


class Query:
    """projects: visible projects only (the caller checks that)"""

    def __init__(self, projects, rng, opts, project_id=None):
        self.projects, self.rng, self.o, self.project_id = projects, rng, opts, project_id
        self.by_host = opts["group"] == "host" or opts["metric"] == "changed" or bool(opts["host"])
        self.p = "run__" if self.by_host else ""
        self.left_out = 0  # Groups that do not fit among the largest ones

    def link(self, group=None, start=None, end=None, **extra) -> str:
        """Address of the job list with exactly the jobs behind a part of the chart"""
        o = self.o
        params = {
            "from": int((start or self.rng.start).timestamp()),
            "to": ceil((end or self.rng.end).timestamp()),
            "project": self.project_id,
            "status": o["status"],
            "mode": o["mode"],
            "tq": o["template"],
            "iq": o["inventory"],
            "hq": o["host"],
            "bad": 1 if o["metric"] == "failed" else "",
            "changed": 1 if o["metric"] == "changed" else "",
            **extra,
        }
        if group is not None and o["group"]:
            name, value = o["group"], group[0]
            if name == "project":
                value = next((p.pk for p in self.projects if p.name == value), None)
            elif name == "user" and not value:
                value = "-"
            params[name] = value
        return reverse("dashboards:jobs") + "?" + urlencode({k: v for k, v in params.items() if v not in ("", None)})

    def _base(self, start, end):
        p, o = self.p, self.o
        qs = (HostResult if self.by_host else Run).objects.filter(
            **{f"{p}project__in": self.projects, f"{p}created_at__gte": start, f"{p}created_at__lt": end}
        )
        for key in ("status", "mode"):
            if o[key]:
                qs = qs.filter(**{p + key: o[key]})
        for key in ("template", "inventory"):
            if o[key]:
                qs = qs.filter(**{f"{p}{key}_name__icontains": o[key]})
        if o["host"]:
            qs = qs.filter(host__icontains=o["host"])
        return qs

    def _aggregates(self) -> dict:
        p = self.p
        if self.by_host:
            bad = Q(state__in=["failed", "unreachable"])
            ok, changed = ~bad, Count("id", filter=Q(changed__gt=0))
        else:
            ok, bad = Q(status=S.SUCCESS), Q(status__in=[S.FAILED, S.ERROR])
            changed = Count("id", filter=Q(pk__isnull=True))
        duration = F(f"{p}finished_at") - F(f"{p}started_at")
        waited = F(f"{p}started_at") - F(f"{p}created_at")
        return {
            "a_n": Count("id"),
            "a_ok": Count("id", filter=ok),
            "a_bad": Count("id", filter=bad),
            "a_changed": changed,
            "a_dur": Sum(duration),
            "a_dur_n": Count("id", filter=Q(**{f"{p}finished_at__isnull": False, f"{p}started_at__isnull": False})),
            "a_max": Max(duration),
            "a_wait": Sum(waited),
            "a_wait_n": Count("id", filter=Q(**{f"{p}started_at__isnull": False})),
        }

    @staticmethod
    def _parts(row) -> Parts:
        return Parts(
            row["a_n"], row["a_ok"], row["a_bad"], row["a_changed"], _seconds(row["a_dur"]), row["a_dur_n"],
            _seconds(row["a_max"]), _seconds(row["a_wait"]), row["a_wait_n"],
        )  # fmt: skip

    def rows(self, *keys, start=None, end=None, only=None, **annotations):
        """(key …, Parts) per combination; only: additional filter"""
        qs = self._base(start or self.rng.start, end or self.rng.end)
        qs = (qs.filter(only) if only is not None else qs).annotate(**annotations)
        names = [*annotations, *keys]
        # order_by(): otherwise the ordering of the model would end up in GROUP BY
        for row in qs.order_by().values(*names).annotate(**self._aggregates()):
            yield tuple(row[n] for n in names), self._parts(row)

    def total(self, start=None, end=None) -> Parts:
        qs = self._base(start or self.rng.start, end or self.rng.end)
        return self._parts(qs.aggregate(**self._aggregates()))

    @property
    def group_field(self) -> str:
        return "host" if self.o["group"] == "host" else self.p + FIELDS[self.o["group"]]

    def trunc(self):
        fn = TruncHour if self.rng.bucket == "hour" else TruncDay
        return fn(f"{self.p}created_at", tzinfo=timezone.get_current_timezone())


def label(group: str, key) -> str:
    if group == "status":
        return str(S(key).label)
    if group == "mode":
        return str(dict(Run.Mode.choices).get(key) or "–")
    if group == "user" and not key:
        return _("Automatic")
    return str(key or "–")


def fmt(value, unit: str) -> str:
    if value is None:
        return "–"
    if unit == "percent":
        return f"{round(value)} %"
    if unit == "time":
        s = round(value)
        if s < 60:
            return f"{value:.1f} s" if 0 < value < 10 else f"{s} s"
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
    return f"{round(value):,}".replace(",", "’")


def nice_max(value: float, unit: str) -> float:
    if unit == "percent":
        return 100
    if unit == "time":
        steps = [2, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 14400, 28800, 57600, 86400]
        return next((s for s in steps if s >= value), ceil(value / 86400) * 86400)
    base = 1
    while True:
        for f in (
            2,
            4,
            6,
            8,
            10,
            12,
            16,
        ):  # the middle stays an integer
            if base * f >= value:
                return base * f
        base *= 10


def _pick_groups(totals: dict, opts) -> tuple[list, set]:
    """The largest groups; the rest goes into "Others" """
    if opts["group"] == "status":
        return [s for s in S.values if s in totals], set()
    size = {k: p.value(opts["metric"]) or 0 for k, p in totals.items()}
    order = sorted(totals, key=lambda k: (-size[k], str(k)))
    return order[: opts["top"]], set(order[opts["top"] :])


REST = object()


def _color_classes(keys, opts) -> dict:
    """Color by name instead of rank: another period colors the same groups as similarly as possible"""
    if opts["group"] == "status":
        return {k: f"st-{k}" for k in keys}
    names = sorted((k for k in keys if k is not REST), key=str)
    return {**{k: f"s{i % MAX_COLORS + 1}" for i, k in enumerate(names)}, REST: "s0"}


# ---------------------------------------------------------------- Displays


def _series(q: Query, opts):
    """Time series: slices, chosen groups and values per slice"""
    spans = timerange.buckets(q.rng)
    starts = [a for a, _b in spans]
    keys = [q.group_field] if opts["group"] else []
    cells: dict = defaultdict(lambda: [Parts() for _s in spans])
    totals: dict = defaultdict(Parts)

    def read(rows, fixed=None):
        for (t, *rest), parts in rows:
            i = bisect_right(starts, t) - 1
            if 0 <= i < len(spans):
                key = rest[0] if rest and fixed is None else fixed if fixed is not None else ""
                cells[key][i].add(parts)
                totals[key].add(parts)

    if not opts["group"]:
        read(q.rows(t=q.trunc()))
        return spans, [""], cells, totals
    # Only the groups first, then the history of the largest: with thousands of hosts the result stays small
    sums = {key: parts for (key,), parts in q.rows(q.group_field)}
    if METRICS[opts["metric"]][2]:  # Groups without a single hit only fill up the legend
        sums = {k: p for k, p in sums.items() if p.value(opts["metric"])} or sums
    chosen, others = _pick_groups(sums, opts)
    q.left_out = len(others)
    if not others:
        read(q.rows(*keys, t=q.trunc()))
        return spans, chosen, cells, totals
    picked = Q(**{f"{q.group_field}__in": [k for k in chosen if k is not None]})
    if None in chosen:
        picked |= Q(**{f"{q.group_field}__isnull": True})
    read(q.rows(*keys, only=picked, t=q.trunc()))
    if opts["visual"] != "timeline":  # there is no "Others" row there
        rest = ~picked if None in chosen else ~picked | Q(**{f"{q.group_field}__isnull": True})
        read(q.rows(only=rest, t=q.trunc()), REST)
        chosen.append(REST)
    return spans, chosen, cells, totals


def _data(first: str, names: list, rows: list) -> dict:
    """Raw values for the CSV export: times in seconds, rates in percent"""
    return {"head": [first, *names], "rows": rows}


def _raw(value):
    return "" if value is None else round(value, 2) if isinstance(value, float) else value


def _axis(q: Query, spans, tips, marks=None) -> list[dict]:
    n = len(spans)
    step = ceil(n / AXIS_LABELS)
    now_word = _("Now") if q.rng.bucket == "hour" else _("Today")
    out = []
    for i, (a, b) in enumerate(spans):
        tip, axis = _labels(q.rng, a, b)
        if (n - 1 - i) % step:
            axis = ""
        elif i == n - 1 and not q.rng.is_custom:
            axis = now_word
        out.append(
            {
                "tip": f"{tip}\n{tips[i]}", "axis": axis, "minor": bool((n - 1 - i) // step % 3),
                "url": q.link(start=a, end=b), "marks": marks[i] if marks else "",
            }
        )  # fmt: skip
    return out


def _linear(points) -> str:
    return "M" + " L".join(f"{a:.1f} {b:.1f}" for a, b in points)


def _step(points) -> str:
    """Steps: the change is in the middle between two slices"""
    out = f"M{points[0][0]:.1f} {points[0][1]:.1f}"
    for (x0, _y0), (x1, y1) in zip(points, points[1:], strict=False):
        out += f" H{(x0 + x1) / 2:.1f} V{y1:.1f} H{x1:.1f}"
    return out


CURVES = {"smooth": _curve, "linear": _linear, "step": _step}


def _edge(points, values, line: str) -> str:
    """The upper edge of a layer, only where the layer has a height: empty layers do not draw over the others"""
    out, drawn = "", False
    for i, part in enumerate(re.findall(r"C[^C]+|L[^L]+|H\S+ V\S+ H\S+", line)):
        high = values[i] or values[i + 1]
        if high:
            start = "" if drawn else f" M{points[i][0]:.1f} {points[i][1]:.1f}"
            out += f"{start} {part.strip()}"
        drawn = high
    return out.strip()


def _dots(points) -> list[dict]:
    return [{"x": f"{a / 10:.2f}%", "y": f"{b:.2f}%"} for a, b in points]


def _over_time(q: Query, opts, unit) -> dict:
    metric, visual = opts["metric"], opts["visual"]
    spans, keys, cells, totals = _series(q, opts)
    n = len(spans)
    names = {k: _("Others") if k is REST else label(opts["group"], k) if opts["group"] else "" for k in keys}
    colors = _color_classes(keys, opts) if opts["group"] else {"": "s1"}
    additive = METRICS[metric][2]
    values = {k: [c.value(metric) for c in cells[k]] for k in keys}
    if additive:
        values = {k: [v or 0 for v in vs] for k, vs in values.items()}
    # Averages and rates: skip slices without jobs instead of dropping to 0
    stacked = visual == "bars" or (visual == "area" and additive)
    columns = [[values[k][i] for k in keys] for i in range(n)]
    tops = [sum(v or 0 for v in c) if stacked else max((v for v in c if v is not None), default=0) for c in columns]
    peak = nice_max(max(tops, default=0), unit)
    x = [(i + 0.5) * 1000 / n for i in range(n)]
    y = lambda v: 100 - 100 * v / peak  # noqa: E731
    tips, marks = [], []  # Tooltip per slice: one line per series with its color
    for i in range(n):
        seen = [k for k in keys if values[k][i] or (not opts["group"] and values[k][i] is not None)]
        lines = [f"{names[k] or METRICS[metric][0]}: {fmt(values[k][i], unit)}" for k in seen]
        if len(seen) > 1 and stacked:
            lines.append(_("Total") + f": {fmt(tops[i], unit)}")
        tips.append("\n".join(lines) or _("no jobs"))
        marks.append(" ".join(colors[k] for k in seen))
    draw = CURVES[opts["curve"]]
    dots = opts["points"] == "on" or (opts["points"] == "auto" and visual == "line" and n <= 31)
    paths, bars = [], []
    base = [0.0] * n
    for k in keys:
        if visual == "bars":
            for i, v in enumerate(values[k]):
                if v:
                    height = 100 * v / peak
                    bars.append(
                        {
                            "cls": colors[k], "x": f"{(i + 0.18) * 1000 / n:.1f}", "w": f"{640 / n:.1f}",
                            "y": f"{y(base[i]) - height:.2f}", "h": f"{height:.2f}",
                        }
                    )  # fmt: skip
                    base[i] += v
            continue
        if visual == "area" and additive:
            below = [(a, y(b)) for a, b in zip(x, base, strict=True)]
            base = [b + (v or 0) for b, v in zip(base, values[k], strict=True)]
            points = [(a, y(v)) for a, v in zip(x, base, strict=True)]
            line = draw(points)
            # Only the band between the layer below and this one: that way half transparent colors do not mix
            area = f"{line} L{draw(below[::-1])[1:]} Z"
            edge = _edge(points, values[k], line) if opts["group"] else line
            paths.append({"cls": colors[k], "line": edge, "area": area, "dots": _dots(points) if dots else []})
            continue
        points = [(a, y(v)) for a, v in zip(x, values[k], strict=True) if v is not None]
        if points:
            path = {"cls": colors[k], "line": draw(points), "area": ""}
            if visual == "area" and len(points) > 1:
                path["area"] = f"{path['line']} L{points[-1][0]:.1f} 100 L{points[0][0]:.1f} 100 Z"
            path["dots"] = _dots(points) if dots or len(points) == 1 else []
            paths.append(path)
    return {
        "cols": _axis(q, spans, tips, marks),
        "paths": paths,
        "bars": bars,
        "single": not opts["group"],
        "points": [(v, _labels(q.rng, *spans[i])[0]) for i, v in enumerate(values[""])] if not opts["group"] else [],
        "ticks": [{"cls": c, "text": fmt(peak * f, unit)} for c, f in (("t0", 0), ("t1", 0.5), ("t2", 1))],
        "legend": [
            {
                "cls": colors[k],
                "name": names[k],
                "value": fmt(totals[k].value(metric), unit),
                "url": "" if k is REST else q.link((k,)),
            }
            for k in keys
            if names[k]
        ],
        "data": _data(
            _("Starts at"),
            [names[k] or str(METRICS[metric][0]) for k in keys],
            [[f"{timezone.localtime(spans[i][0]):%Y-%m-%d %H:%M}", *map(_raw, columns[i])] for i in range(n)],
        ),
        "empty": not any(p.n for p in totals.values()),
    }


def _grouped(q: Query, opts):
    totals: dict = defaultdict(Parts)
    for (key,), parts in q.rows(q.group_field):
        totals[key].add(parts)
    chosen, others = _pick_groups(totals, opts)
    return totals, chosen, others


def _ranking(q, opts, unit) -> dict:
    share = _("Share")  # not in the f-string, otherwise makemessages does not find the text
    totals, chosen, others = _grouped(q, opts)
    values = [(k, totals[k].value(opts["metric"])) for k in chosen]
    # For counts, groups with 0 say nothing
    values = [(k, v) for k, v in values if v is not None and (v or unit == "percent")]
    peak = 100 if unit == "percent" else max((v for _k, v in values), default=0) or 1
    # Share of the whole, not only of the groups shown
    whole = sum(p.value(opts["metric"]) or 0 for p in totals.values()) if METRICS[opts["metric"]][2] else 0
    colors = _color_classes(chosen, opts) if opts["group"] == "status" else {}
    return {
        "rows": [
            {
                "name": label(opts["group"], k), "value": fmt(v, unit), "w": f"{100 * v / peak:.2f}",
                "cls": colors.get(k, "s1"), "url": q.link((k,)),
                "tip": f"{label(opts['group'], k)}\n{METRICS[opts['metric']][0]}: {fmt(v, unit)}"
                + (f"\n{share}: {round(100 * v / whole)} %" if whole else ""),
            }
            for k, v in values
        ],
        "data": _data(
            str(GROUPS[opts["group"]]), [str(METRICS[opts["metric"]][0])],
            [[label(opts["group"], k), _raw(v)] for k, v in values],
        ),
        "more": len(others),
        "empty": not values,
    }  # fmt: skip


DONUT_C = 2 * 3.141592653589793 * 52


def _donut(q, opts, unit) -> dict:
    share = _("Share")
    totals, chosen, others = _grouped(q, opts)
    for key in others:
        totals[REST].add(totals[key])
    keys = [*chosen, REST] if others else chosen
    colors = _color_classes(keys, opts)
    values = {k: totals[k].value(opts["metric"]) or 0 for k in keys}
    whole = sum(values.values())
    arcs, offset = [], 0.0
    for k in keys:
        if not values[k]:
            continue
        length = DONUT_C * values[k] / whole
        gap = 1.5 if length > 4 and len(keys) > 1 else 0
        name = _("Others") if k is REST else label(opts["group"], k)
        tip = f"{name}\n{METRICS[opts['metric']][0]}: {fmt(values[k], unit)}"
        arcs.append(
            {
                "cls": colors[k], "dash": f"{length - gap:.2f} {DONUT_C - length + gap:.2f}",
                "offset": f"{-offset:.2f}", "x": f"{100 * offset / DONUT_C:.2f}",
                "w": f"{max(0.4, 100 * length / DONUT_C - (0.4 if len(keys) > 1 else 0)):.2f}",
                "tip": f"{tip}\n{share}: {round(100 * values[k] / whole)} %",
            }
        )  # fmt: skip
        offset += length
    return {
        "arcs": arcs,
        "whole": fmt(whole, unit),
        "legend": [
            {
                "cls": colors[k], "name": _("Others") if k is REST else label(opts["group"], k),
                "value": fmt(values[k], unit), "share": f"{round(100 * values[k] / whole)} %",
                "url": "" if k is REST else q.link((k,)),
            }
            for k in keys
            if values[k]
        ],
        "data": _data(
            str(GROUPS[opts["group"]]), [str(METRICS[opts["metric"]][0])],
            [[_("Others") if k is REST else label(opts["group"], k), _raw(values[k])] for k in keys],
        ),
        "empty": not whole,
    }  # fmt: skip


def _tone(value, opts, unit) -> str:
    """Color by the limits; if "critical" is smaller than "warning", less counts as worse. A chosen color stays as long
    as no limit is reached"""
    warn, crit = opts["warn"], opts["crit"]
    if value is None or (warn is None and crit is None):
        return ""
    v = value / 60 if unit == "time" else value
    lower_is_worse = crit < warn if warn is not None and crit is not None else METRICS[opts["metric"]][3] == 1
    hit = (lambda limit: v <= limit) if lower_is_worse else (lambda limit: v >= limit)
    if crit is not None and hit(crit):
        return "bad"
    if warn is not None and hit(warn):
        return "warn"
    return "" if opts["color"] else "good"


def _number(q, opts, unit) -> dict:
    metric = opts["metric"]
    now = q.total().value(metric)
    before = q.total(q.rng.prev_start, q.rng.prev_end).value(metric)
    delta = None
    if now is not None and before is not None:
        diff = now - before
        direction = METRICS[metric][3]
        sign = "+" if diff > 0 else "−" if diff < 0 else "±"
        delta = {
            "text": sign + (f"{abs(round(diff))}" if unit == "percent" else fmt(abs(diff), unit)),
            "cls": "" if not direction or not round(diff, 1) else "is-good" if diff * direction > 0 else "is-bad",
        }
    look = opts["look"]
    style = {"2": {"visual": "bars"}, "3": {"visual": "line", "curve": "step"}}.get(look, {"visual": "area"})
    spark = _over_time(q, {**opts, "group": "", "points": "off", **style}, unit)
    return {
        "more": _number_more(spark["points"], before, unit),
        "value": fmt(now, unit), "tone": _tone(now, opts, unit), "delta": delta, "spark": spark, "empty": False,
        "url": q.link(), "data": spark["data"],
    }  # fmt: skip


def _number_more(points, before, unit) -> list[dict]:
    """Context of the number, visible as soon as the widget is high enough"""
    known = [p for p in points if p[0] is not None]
    rows = [{"name": _("Previous period"), "value": fmt(before, unit), "at": ""}]
    if len(known) > 1:
        high, low = max(known, key=lambda p: p[0]), min(known, key=lambda p: p[0])
        rows += [
            {"name": _("Highest"), "value": fmt(high[0], unit), "at": high[1]},
            {"name": _("Lowest"), "value": fmt(low[0], unit), "at": low[1]},
            {"name": _("Average"), "value": fmt(sum(p[0] for p in known) / len(known), unit), "at": ""},
        ]
    return rows


def _gauge(q, opts, unit) -> dict:
    value = q.total().value(opts["metric"])
    limits = [v * (60 if unit == "time" else 1) for v in (opts["warn"], opts["crit"]) if v is not None]
    top = 100 if unit == "percent" else nice_max(max([value or 0, *[v * 1.25 for v in limits]]), unit)
    half = 3.141592653589793 * 50
    share = min(1.0, (value or 0) / top)
    tone = _tone(value, opts, unit)
    if not tone and not opts["color"] and opts["metric"] == "rate" and value is not None:
        tone = "good" if value >= 80 else "warn" if value >= 50 else "bad"
    return {
        "value": fmt(value, unit), "tone": tone, "dash": f"{half * share:.2f} {half * 2:.2f}", "max": fmt(top, unit),
        "min": fmt(0, unit), "empty": False, "url": q.link(),
        "tip": "\n".join(
            [f"{METRICS[opts['metric']][0]}: {fmt(value, unit)}"]
            + [
                f"{name}: {fmt(v * (60 if unit == 'time' else 1), unit)}"
                for name, v in ((_("Warning at"), opts["warn"]), (_("Critical at"), opts["crit"])) if v is not None
            ]
        ),
        "data": _data(_("Metric"), [str(METRICS[opts["metric"]][0])], [[q.rng.label, _raw(value)]]),
    }  # fmt: skip


def _heatmap(q, opts, unit) -> dict:
    tz = timezone.get_current_timezone()
    field = f"{q.p}created_at"
    cells: dict = {}
    for (day, hour), parts in q.rows(d=ExtractIsoWeekDay(field, tzinfo=tz), h=ExtractHour(field, tzinfo=tz)):
        cells[(day - 1, hour)] = parts.value(opts["metric"])
    peak = max((v for v in cells.values() if v), default=0)
    rows = []
    for d in range(7):
        row = []
        for h in range(24):
            v = cells.get((d, h))
            level = 0 if not v or not peak else min(5, 1 + int(5 * v / peak * 0.999))
            text = fmt(v, unit) if v is not None else _("no jobs")
            tip = f"{WEEKDAYS[d]} {h:02d}:00–{(h + 1) % 24:02d}:00\n{text}"
            row.append({"cls": f"heat-{level}", "tip": tip, "url": q.link(wd=d + 1, h=h) if v else ""})
        rows.append({"name": WEEKDAYS_ABBR[d], "cells": row})
    return {
        "rows": rows, "hours": [f"{h:02d}" if h % 3 == 0 else "" for h in range(24)], "max": fmt(peak, unit),
        "empty": not cells,
        "data": _data(
            _("Weekday"), [f"{h:02d}" for h in range(24)],
            [[str(WEEKDAYS[d]), *(_raw(cells.get((d, h))) for h in range(24))] for d in range(7)],
        ),
    }  # fmt: skip


def _timeline(q, opts, unit) -> dict:
    spans, keys, cells, _totals = _series(q, {**opts, "metric": "jobs"})
    rows = []
    for k in keys:
        if k is REST:
            continue
        row = []
        for i, (a, b) in enumerate(spans):
            c = cells[k][i]
            state = "none" if not c.ok + c.bad else "ok" if not c.bad else "bad" if not c.ok else "mixed"
            text = _("%(ok)s successful, %(bad)s failed") % {"ok": c.ok, "bad": c.bad}
            tip = f"{label(opts['group'], k)}, {_labels(q.rng, a, b)[0]}\n{text if c.ok + c.bad else '–'}"
            row.append({"cls": f"tl-{state}", "tip": tip, "url": q.link((k,), a, b) if c.n else ""})
        rows.append({"name": label(opts["group"], k), "cells": row})
    shown = [k for k in keys if k is not REST]
    data = _data(
        _("Starts at"),
        [f"{label(opts['group'], k)} {x}" for k in shown for x in (_("successful"), _("failed"))],
        [
            [f"{timezone.localtime(a):%Y-%m-%d %H:%M}", *(v for k in shown for v in (cells[k][i].ok, cells[k][i].bad))]
            for i, (a, _b) in enumerate(spans)
        ],
    )
    return {
        "rows": rows, "cols": _axis(q, spans, [""] * len(spans)), "empty": not rows, "data": data,
        "more": q.left_out,
    }  # fmt: skip


def _table(q, opts, unit) -> dict:
    totals, chosen, others = _grouped(q, opts)
    return {
        "group": GROUPS[opts["group"]],
        "rows": [
            {
                "name": label(opts["group"], k), "jobs": p.n, "failed": p.bad, "rate": fmt(p.value("rate"), "percent"),
                "avg": fmt(p.value("avg"), "time"), "max": fmt(p.value("max"), "time"),
                "url": q.link((k,), bad=""),
            }
            for k in chosen
            for p in [totals[k]]
        ],
        "more": len(others),
        "data": _data(
            str(GROUPS[opts["group"]]),
            [_("Jobs"), _("Errors"), _("Success rate"), _("Avg. duration"), _("Max. duration")],
            [
                [label(opts["group"], k), p.n, p.bad, *(_raw(p.value(m)) for m in ("rate", "avg", "max"))]
                for k in sorted(totals, key=lambda k: -totals[k].n) for p in [totals[k]]
            ],
        ),
        "empty": not chosen,
    }  # fmt: skip


RENDER = {
    "line": _over_time, "area": _over_time, "bars": _over_time, "ranking": _ranking, "donut": _donut,
    "number": _number, "gauge": _gauge, "heatmap": _heatmap, "timeline": _timeline, "table": _table,
}  # fmt: skip


def build(projects, rng, opts, project_id=None) -> dict:
    unit = METRICS[opts["metric"]][1]
    q = Query(projects, rng, opts, project_id)
    # Every gradient needs its own ID on the page, otherwise the color of the first one applies everywhere
    # Layers on top of each other start strong, a single area stays light
    layers = opts["visual"] == "area" and opts["group"]
    auto = "90" if layers else "30" if opts["visual"] in ("area", "number") else "0"
    out = {"uid": token_hex(4), "fade": opts["fill"] or auto}
    return {**out, "visual": opts["visual"], "c": RENDER[opts["visual"]](q, opts, unit), "url": q.link()}
