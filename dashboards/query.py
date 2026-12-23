"""Diagramm-Baukasten: Messwert, Gruppierung, Filter und Darstellung frei wählbar

Jede Abfrage liefert Summen (Anzahl, Dauer …) pro Zeitabschnitt und Gruppe. Daraus entsteht der Messwert erst am
Schluss, deshalb stimmen Durchschnitte und Quoten auch für «Weitere» und für Wochen
"""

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
    "line": gettext_lazy("Linie"),
    "area": gettext_lazy("Fläche"),
    "bars": gettext_lazy("Balken über die Zeit"),
    "ranking": gettext_lazy("Rangliste"),
    "donut": gettext_lazy("Ring"),
    "number": gettext_lazy("Einzelne Zahl"),
    "gauge": gettext_lazy("Tacho"),
    "heatmap": gettext_lazy("Heatmap (Wochentag und Stunde)"),
    "timeline": gettext_lazy("Status-Verlauf"),
    "table": gettext_lazy("Tabelle"),
}
# Einheit, zusammenzählbar (Anteile und Stapel erlaubt), Richtung: 1 = mehr ist besser, -1 = weniger ist besser
METRICS = {
    "jobs": (gettext_lazy("Jobs"), "count", True, 0),
    "failed": (gettext_lazy("Fehlgeschlagen"), "count", True, -1),
    "changed": (gettext_lazy("Hosts mit Änderungen"), "count", True, 0),
    "rate": (gettext_lazy("Erfolgsquote"), "percent", False, 1),
    "avg": (gettext_lazy("Dauer (Durchschnitt)"), "time", False, -1),
    "max": (gettext_lazy("Dauer (Maximum)"), "time", False, -1),
    "sum": (gettext_lazy("Laufzeit (Summe)"), "time", True, 0),
    "wait": (gettext_lazy("Wartezeit bis zum Start"), "time", False, -1),
}
GROUPS = {
    "": gettext_lazy("Keine"),
    "status": gettext_lazy("Status"),
    "project": gettext_lazy("Projekt"),
    "template": gettext_lazy("Job-Template"),
    "inventory": gettext_lazy("Inventory"),
    "mode": gettext_lazy("Modus"),
    "user": gettext_lazy("Gestartet von"),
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
# Aussehen: nur feste Werte, sie werden zu CSS-Klassen
COLORS = {
    "1": gettext_lazy("Petrol"), "2": gettext_lazy("Orange"), "3": gettext_lazy("Blau"), "4": gettext_lazy("Gelb"),
    "5": gettext_lazy("Pink"), "6": gettext_lazy("Violett"), "7": gettext_lazy("Grün"), "8": gettext_lazy("Türkis"),
    "9": gettext_lazy("Hellblau"), "10": gettext_lazy("Indigo"), "11": gettext_lazy("Magenta"),
    "12": gettext_lazy("Weinrot"), "13": gettext_lazy("Braun"), "14": gettext_lazy("Limette"),
    "15": gettext_lazy("Grau"),
}  # fmt: skip
STYLES = {
    "look": {
        "": gettext_lazy("Automatisch"),
        "1": gettext_lazy("Variante 1"),
        "2": gettext_lazy("Variante 2"),
        "3": gettext_lazy("Variante 3"),
    },
    "color": {"": gettext_lazy("Automatisch"), **COLORS},
    "curve": {"smooth": gettext_lazy("Weich"), "linear": gettext_lazy("Gerade"), "step": gettext_lazy("Stufen")},
    "width": {"1": "1", "2": "2", "3": "3", "4": "4"},
    "dash": {
        "solid": gettext_lazy("Durchgezogen"),
        "dash": gettext_lazy("Gestrichelt"),
        "dots": gettext_lazy("Gepunktet"),
    },
    "fill": {
        "": gettext_lazy("Automatisch"),
        "0": gettext_lazy("Keine"),
        "15": "15 %",
        "30": "30 %",
        "60": "60 %",
        "90": "90 %",
    },
    "points": {"auto": gettext_lazy("Automatisch"), "on": gettext_lazy("Immer"), "off": gettext_lazy("Nie")},
    "legend": {"bottom": gettext_lazy("Unten"), "right": gettext_lazy("Rechts"), "off": gettext_lazy("Ausblenden")},
}
# So viele Darstellungen gibt es pro Diagrammtyp. «Automatisch» wechselt sie innerhalb eines Dashboards ab
LOOKS = {"number": 3, "ranking": 3, "donut": 2, "gauge": 2, "timeline": 2}
# Automatische Farben eines Dashboards: benachbarte Werte liegen weit auseinander, die Farbe des Dashboards kommt zuerst
AUTO_COLORS = ("1", "2", "6", "4", "3", "5", "8", "11", "13", "9", "10", "12", "14", "7", "15")
DEFAULTS = {
    "visual": "bars", "metric": "jobs", "group": "", "top": 5, "status": "", "mode": "", "template": "",
    "inventory": "", "host": "", "warn": None, "crit": None,
    "look": "", "color": "",
    "curve": "smooth", "width": "2", "dash": "solid", "fill": "", "points": "auto", "legend": "bottom",
}  # fmt: skip


def clean_opts(raw) -> dict:
    """Nur bekannte Werte; unpassende Kombinationen werden durch die nächstliegende ersetzt"""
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
    """Ob eine Farbe etwas bewirkt: bei Status, Zeitachse und Tabelle hat jede Farbe schon eine Bedeutung"""
    return opts.get("visual") not in (None, "timeline", "table") and opts.get("group") != "status"


def auto_rule(kind: str, opts: dict) -> str:
    """«1»: nächste freie Farbe, «bad»: rot, falls noch keines rot ist, «»: keine automatische Farbe"""
    if opts.get("color") or not (kind == "slow" or takes_color(opts)):
        return ""
    if opts.get("visual") == "gauge" and opts.get("metric") == "rate":
        return ""  # grün, gelb oder rot je nach Quote
    return "bad" if opts.get("metric") == "failed" and not opts.get("group") else "1"


def auto_colors(widgets: list[tuple[str, dict]], lead: str = "1") -> list[str]:
    """Farbe pro Widget («» = keine automatische). Jede kommt erst wieder vor, wenn alle vergeben sind.
    Nur das erste Widget mit Fehlern ist rot, sonst wäre ein Dashboard über Fehler einfarbig"""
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
        metric = str(_("Kennzahlen"))
    elif opts["visual"] == "heatmap":
        metric = f"{metric} · " + _("Wochentag und Stunde")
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
    """projects: nur sichtbare Projekte (die Prüfung macht der Aufrufer)"""

    def __init__(self, projects, rng, opts, project_id=None):
        self.projects, self.rng, self.o, self.project_id = projects, rng, opts, project_id
        self.by_host = opts["group"] == "host" or opts["metric"] == "changed" or bool(opts["host"])
        self.p = "run__" if self.by_host else ""
        self.left_out = 0  # Gruppen, die keinen Platz unter den grössten haben

    def link(self, group=None, start=None, end=None, **extra) -> str:
        """Adresse der Jobliste mit genau den Jobs hinter einem Teil des Diagramms"""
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
        """(Schlüssel …, Parts) pro Kombination; only: zusätzlicher Filter"""
        qs = self._base(start or self.rng.start, end or self.rng.end)
        qs = (qs.filter(only) if only is not None else qs).annotate(**annotations)
        names = [*annotations, *keys]
        # order_by(): die Sortierung des Modells käme sonst in GROUP BY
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
        return str(Run.Mode(key).label)
    if group == "user" and not key:
        return _("Automatisch")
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
        ):  # die Mitte bleibt eine ganze Zahl
            if base * f >= value:
                return base * f
        base *= 10


def _pick_groups(totals: dict, opts) -> tuple[list, set]:
    """Die grössten Gruppen; der Rest kommt in «Weitere»"""
    if opts["group"] == "status":
        return [s for s in S.values if s in totals], set()
    size = {k: p.value(opts["metric"]) or 0 for k, p in totals.items()}
    order = sorted(totals, key=lambda k: (-size[k], str(k)))
    return order[: opts["top"]], set(order[opts["top"] :])


REST = object()


def _color_classes(keys, opts) -> dict:
    """Farbe nach Name statt nach Rang: ein anderer Zeitraum färbt dieselben Gruppen möglichst gleich"""
    if opts["group"] == "status":
        return {k: f"st-{k}" for k in keys}
    names = sorted((k for k in keys if k is not REST), key=str)
    return {**{k: f"s{i % MAX_COLORS + 1}" for i, k in enumerate(names)}, REST: "s0"}


# ---------------------------------------------------------------- Darstellungen


def _series(q: Query, opts):
    """Zeitreihe: Abschnitte, gewählte Gruppen und Werte je Abschnitt"""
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
    # Zuerst nur die Gruppen, dann den Verlauf der grössten: mit Tausenden Hosts bleibt das Ergebnis klein
    sums = {key: parts for (key,), parts in q.rows(q.group_field)}
    if METRICS[opts["metric"]][2]:  # Gruppen ohne einen einzigen Treffer füllen nur die Legende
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
    if opts["visual"] != "timeline":  # dort gibt es keine Zeile «Weitere»
        rest = ~picked if None in chosen else ~picked | Q(**{f"{q.group_field}__isnull": True})
        read(q.rows(only=rest, t=q.trunc()), REST)
        chosen.append(REST)
    return spans, chosen, cells, totals


def _data(first: str, names: list, rows: list) -> dict:
    """Rohwerte für den CSV-Export: Zeiten in Sekunden, Quoten in Prozent"""
    return {"head": [first, *names], "rows": rows}


def _raw(value):
    return "" if value is None else round(value, 2) if isinstance(value, float) else value


def _axis(q: Query, spans, tips, marks=None) -> list[dict]:
    n = len(spans)
    step = ceil(n / AXIS_LABELS)
    now_word = _("Jetzt") if q.rng.bucket == "hour" else _("Heute")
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
    """Stufen: der Wechsel liegt in der Mitte zwischen zwei Abschnitten"""
    out = f"M{points[0][0]:.1f} {points[0][1]:.1f}"
    for (x0, _y0), (x1, y1) in zip(points, points[1:], strict=False):
        out += f" H{(x0 + x1) / 2:.1f} V{y1:.1f} H{x1:.1f}"
    return out


CURVES = {"smooth": _curve, "linear": _linear, "step": _step}


def _dots(points) -> list[dict]:
    return [{"x": f"{a / 10:.2f}%", "y": f"{b:.2f}%"} for a, b in points]


def _over_time(q: Query, opts, unit) -> dict:
    metric, visual = opts["metric"], opts["visual"]
    spans, keys, cells, totals = _series(q, opts)
    n = len(spans)
    names = {k: _("Weitere") if k is REST else label(opts["group"], k) if opts["group"] else "" for k in keys}
    colors = _color_classes(keys, opts) if opts["group"] else {"": "s1"}
    additive = METRICS[metric][2]
    values = {k: [c.value(metric) for c in cells[k]] for k in keys}
    if additive:
        values = {k: [v or 0 for v in vs] for k, vs in values.items()}
    # Durchschnitte und Quoten: Abschnitte ohne Jobs überspringen statt auf 0 fallen lassen
    stacked = visual == "bars" or (visual == "area" and additive)
    columns = [[values[k][i] for k in keys] for i in range(n)]
    tops = [sum(v or 0 for v in c) if stacked else max((v for v in c if v is not None), default=0) for c in columns]
    peak = nice_max(max(tops, default=0), unit)
    x = [(i + 0.5) * 1000 / n for i in range(n)]
    y = lambda v: 100 - 100 * v / peak  # noqa: E731
    tips, marks = [], []  # Hinweis pro Abschnitt: eine Zeile pro Reihe, dazu ihre Farbe
    for i in range(n):
        seen = [k for k in keys if values[k][i] or (not opts["group"] and values[k][i] is not None)]
        lines = [f"{names[k] or METRICS[metric][0]}: {fmt(values[k][i], unit)}" for k in seen]
        if len(seen) > 1 and stacked:
            lines.append(_("Summe") + f": {fmt(tops[i], unit)}")
        tips.append("\n".join(lines) or _("keine Jobs"))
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
            # Nur das Band zwischen der Schicht darunter und dieser: so mischen sich halb durchsichtige Farben nicht
            area = f"{line} L{draw(below[::-1])[1:]} Z"
            paths.append({"cls": colors[k], "line": line, "area": area, "dots": _dots(points) if dots else []})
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
            _("Beginn"),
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
    share = _("Anteil")  # nicht im f-String, sonst findet makemessages den Text nicht
    totals, chosen, others = _grouped(q, opts)
    values = [(k, totals[k].value(opts["metric"])) for k in chosen]
    # Bei Anzahlen sagen Gruppen mit 0 nichts aus
    values = [(k, v) for k, v in values if v is not None and (v or unit == "percent")]
    peak = 100 if unit == "percent" else max((v for _k, v in values), default=0) or 1
    # Anteil am Ganzen, nicht nur an den gezeigten Gruppen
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
    share = _("Anteil")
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
        name = _("Weitere") if k is REST else label(opts["group"], k)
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
                "cls": colors[k], "name": _("Weitere") if k is REST else label(opts["group"], k),
                "value": fmt(values[k], unit), "share": f"{round(100 * values[k] / whole)} %",
                "url": "" if k is REST else q.link((k,)),
            }
            for k in keys
            if values[k]
        ],
        "data": _data(
            str(GROUPS[opts["group"]]), [str(METRICS[opts["metric"]][0])],
            [[_("Weitere") if k is REST else label(opts["group"], k), _raw(values[k])] for k in keys],
        ),
        "empty": not whole,
    }  # fmt: skip


def _tone(value, opts, unit) -> str:
    """Farbe nach den Schwellwerten; ist «kritisch» kleiner als «Warnung», gilt weniger als schlechter.
    Eine gewählte Farbe bleibt, solange kein Schwellwert erreicht ist"""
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
    """Einordnung der Zahl, sichtbar sobald das Widget hoch genug ist"""
    known = [p for p in points if p[0] is not None]
    rows = [{"name": _("Vorzeitraum"), "value": fmt(before, unit), "at": ""}]
    if len(known) > 1:
        high, low = max(known, key=lambda p: p[0]), min(known, key=lambda p: p[0])
        rows += [
            {"name": _("Höchster Wert"), "value": fmt(high[0], unit), "at": high[1]},
            {"name": _("Tiefster Wert"), "value": fmt(low[0], unit), "at": low[1]},
            {"name": _("Durchschnitt"), "value": fmt(sum(p[0] for p in known) / len(known), unit), "at": ""},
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
                for name, v in ((_("Warnung ab"), opts["warn"]), (_("Kritisch ab"), opts["crit"])) if v is not None
            ]
        ),
        "data": _data(_("Messwert"), [str(METRICS[opts["metric"]][0])], [[q.rng.label, _raw(value)]]),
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
            text = fmt(v, unit) if v is not None else _("keine Jobs")
            tip = f"{WEEKDAYS[d]} {h:02d}:00–{(h + 1) % 24:02d}:00\n{text}"
            row.append({"cls": f"heat-{level}", "tip": tip, "url": q.link(wd=d + 1, h=h) if v else ""})
        rows.append({"name": WEEKDAYS_ABBR[d], "cells": row})
    return {
        "rows": rows, "hours": [f"{h:02d}" if h % 3 == 0 else "" for h in range(24)], "max": fmt(peak, unit),
        "empty": not cells,
        "data": _data(
            _("Wochentag"), [f"{h:02d}" for h in range(24)],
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
            text = _("%(ok)s erfolgreich, %(bad)s fehlgeschlagen") % {"ok": c.ok, "bad": c.bad}
            tip = f"{label(opts['group'], k)}, {_labels(q.rng, a, b)[0]}\n{text if c.ok + c.bad else '–'}"
            row.append({"cls": f"tl-{state}", "tip": tip, "url": q.link((k,), a, b) if c.n else ""})
        rows.append({"name": label(opts["group"], k), "cells": row})
    shown = [k for k in keys if k is not REST]
    data = _data(
        _("Beginn"),
        [f"{label(opts['group'], k)} {x}" for k in shown for x in (_("erfolgreich"), _("fehlgeschlagen"))],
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
            [_("Jobs"), _("Fehler"), _("Erfolgsquote"), _("Dauer Ø"), _("Dauer max.")],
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
    # Jeder Verlauf braucht eine eigene Kennung auf der Seite, sonst gilt überall die Farbe des ersten
    out = {"uid": token_hex(4), "fade": opts["fill"] or ("30" if opts["visual"] in ("area", "number") else "0")}
    return {**out, "visual": opts["visual"], "c": RENDER[opts["visual"]](q, opts, unit), "url": q.link()}
