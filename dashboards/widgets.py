"""Widgets der Übersicht: Katalog, Prüfung der gespeicherten Anordnung und die Daten dazu

Eine Anordnung ist eine Liste von Widgets in ihrer Reihenfolge, jedes mit Breite (von 12 Spalten) und Höhe (in
Rasterzeilen). Daten kommen immer nur aus Projekten, die die Person jetzt sehen darf, egal was gespeichert ist
"""

import json
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from math import ceil
from secrets import token_hex

from django.core.exceptions import ValidationError
from django.db.models import Avg, Count, F
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from dashboards import query
from projects.permissions import can, visible_projects
from runs.models import Run
from ui import dashboard, timerange

COLUMNS = 12
# Kleinste Grösse (Spalten, Zeilen) beim Ziehen, damit ein Diagramm lesbar bleibt; sonst gilt die des Widgets
VISUAL_MIN = {
    "line": (3, 4), "area": (3, 4), "bars": (3, 4), "donut": (3, 4),
    "heatmap": (5, 5), "timeline": (5, 4), "table": (5, 3),
}  # fmt: skip
MIN_W, MAX_H = 3, 16
MAX_WIDGETS = 24
MAX_TITLE, MAX_TEXT = 80, 2000
# Zeilen in Listen; die Seite zeigt davon so viele, wie in das Widget passen (dashboard.js)
ROWS = 20


@dataclass(frozen=True)
class Widget:
    title: str
    text: str
    icon: str
    w: int
    h: int
    min_w: int = MIN_W
    min_h: int = 3


CATALOG: dict[str, Widget] = {
    "overview": Widget(
        gettext_lazy("Erfolgsquote und Zähler"),
        gettext_lazy("Ring, Jobs pro Status und Vergleich mit dem Vorzeitraum"),
        "check", 12, 5, 6, 5,
    ),
    "rate": Widget(gettext_lazy("Erfolgsquote"), gettext_lazy("Nur der Ring"), "check", 3, 5, 3, 4),
    "counts": Widget(gettext_lazy("Jobs pro Status"), gettext_lazy("Sechs Zähler"), "list", 6, 4, 3, 3),
    "trend": Widget(
        gettext_lazy("Verlauf der Erfolgsquote"), gettext_lazy("Kurve über den Zeitraum"), "drift", 12, 5, 4, 4
    ),
    "volume": Widget(
        gettext_lazy("Anzahl Jobs"), gettext_lazy("Balken: erfolgreich und fehlgeschlagen"), "sliders", 6, 5, 4, 4
    ),
    "fix": Widget(
        gettext_lazy("Zuerst beheben"),
        gettext_lazy("Job-Templates, deren letzter Job fehlgeschlagen ist"),
        "alert", 6, 8, 3, 3,
    ),
    "hosts": Widget(
        gettext_lazy("Hosts mit den meisten Fehlern"), gettext_lazy("Rangliste im Zeitraum"), "server", 4, 5
    ),
    "recent": Widget(gettext_lazy("Letzte Jobs"), gettext_lazy("Die neuesten Jobs mit Status"), "play", 6, 8, 4),
    "running": Widget(
        gettext_lazy("Laufende Jobs"), gettext_lazy("Was gerade läuft oder wartet"), "rotate", 4, 5
    ),
    "templates": Widget(
        gettext_lazy("Schnellstart"),
        gettext_lazy("Die meistbenutzten Job-Templates mit Check-Mode und Apply"),
        "play", 6, 6, 4,
    ),
    "slow": Widget(
        gettext_lazy("Längste Jobs"), gettext_lazy("Durchschnittliche Dauer pro Job-Template"), "clock", 4, 5
    ),
    "drift": Widget(
        gettext_lazy("Drift"), gettext_lazy("Hosts, die vom Playbook abweichen"), "drift", 6, 5
    ),
    "schedules": Widget(
        gettext_lazy("Nächste Zeitpläne"), gettext_lazy("Welche Jobs als Nächstes starten"), "calendar", 4, 5
    ),
    "approvals": Widget(
        gettext_lazy("Offene Freigaben"), gettext_lazy("Workflows, die auf eine Entscheidung warten"), "lock", 4, 4
    ),
    "projects": Widget(gettext_lazy("Deine Projekte"), gettext_lazy("Liste mit Beschreibung"), "folder", 12, 4),
    "note": Widget(gettext_lazy("Notiz"), gettext_lazy("Eigener Text, zum Beispiel Links oder Regeln"), "edit", 4, 4),
}  # fmt: skip

CHART = Widget(
    gettext_lazy("Eigenes Diagramm"), gettext_lazy("Messwert, Gruppierung und Darstellung frei wählen"), "sliders", 6, 5
)
CATALOG["chart"] = CHART


# Ohne Zeitraum: zeigen immer den aktuellen Stand
NO_PERIOD = {"running", "drift", "schedules", "approvals", "projects", "note"}
STANDARD = [
    {"type": t, "w": w, "h": h, "title": "", "project": None, "text": "", "period": "", "opts": {}}
    for t, w, h in (("overview", 12, 5), ("trend", 12, 5), ("fix", 6, 8), ("recent", 6, 8), ("projects", 12, 4))
]


def clean_widget(raw) -> dict:
    if not isinstance(raw, dict) or raw.get("type") not in CATALOG:
        raise ValidationError(_("Unbekanntes Widget"))
    spec = CATALOG[raw["type"]]

    def number(value, low, high, default):
        if isinstance(value, bool) or not isinstance(value, int | str) or not str(value).isdigit():
            return default
        return min(high, max(low, int(value)))

    project = number(raw.get("project") or "", 1, 2**62, None)
    return {
        "type": raw["type"],
        "w": number(raw.get("w"), spec.min_w, COLUMNS, spec.w),
        "h": number(raw.get("h"), spec.min_h, MAX_H, spec.h),
        "title": str(raw.get("title") or "").strip()[:MAX_TITLE],
        "project": project,
        "text": str(raw.get("text") or "")[:MAX_TEXT] if raw["type"] == "note" else "",
        "period": raw["period"] if raw.get("period") in timerange.PRESETS and raw["type"] not in NO_PERIOD else "",
        "opts": query.clean_opts(raw.get("opts")) if raw["type"] == "chart" else {},
    }


def clean_layout(raw: str) -> list[dict]:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError(_("Die Anordnung konnte nicht gelesen werden")) from exc
    if not isinstance(data, list):
        raise ValidationError(_("Die Anordnung konnte nicht gelesen werden"))
    if len(data) > MAX_WIDGETS:
        raise ValidationError(_("Höchstens %(n)s Widgets pro Dashboard") % {"n": MAX_WIDGETS})
    return [clean_widget(w) for w in data]


class Builder:
    """Baut die Widgets einer Seite; Kennzahlen pro Projektfilter nur einmal berechnet"""

    def __init__(self, user, rng):
        self.user, self.rng = user, rng
        self._stats: dict[tuple, dict] = {}
        self._seen: Counter = Counter()

    @cached_property
    def projects(self) -> list:
        return list(visible_projects(self.user).order_by("name"))

    def _scope(self, project_id) -> list:
        return [p for p in self.projects if project_id is None or p.pk == project_id]

    def _runs(self, project_id):
        return Run.objects.filter(project__in=self._scope(project_id))

    def range_of(self, item):
        """Eigener Zeitraum des Widgets, sonst der des Dashboards"""
        return timerange.resolve({"zeitraum": item["period"]})[0] if item["period"] else self.rng

    def stats(self, item) -> dict:
        key = (item["project"], item["period"])
        if key not in self._stats:
            self._stats[key] = dashboard.build(self._runs(item["project"]), self.range_of(item))
        return self._stats[key]

    def _look(self, opts: dict) -> str:
        """Darstellung: gewählt oder reihum, damit gleiche Diagrammtypen auf einem Dashboard verschieden aussehen"""
        visual = opts.get("visual")
        count = query.LOOKS.get(visual, 1)
        turn = self._seen[visual] % count + 1
        self._seen[visual] += 1
        return str(min(int(opts.get("look") or turn), count))

    def build(self, item: dict) -> dict:
        spec = CATALOG[item["type"]]
        opts_json = json.dumps(item["opts"])
        item = {**item, "opts": {**item["opts"], "look": self._look(item["opts"])}} if item["opts"] else item
        scope = self._scope(item["project"])
        minimum = VISUAL_MIN.get(item["opts"].get("visual"), (spec.min_w, spec.min_h))
        out = {
            **item,
            "spec": spec,
            "uid": token_hex(4),
            "min_w": minimum[0],
            "min_h": minimum[1],
            "heading": item["title"] or spec.title,
            "project_name": scope[0].name if item["project"] and scope else "",
            "template": f"dashboards/w/{item['type']}.html",
            "from": str(int(self.range_of(item).start.timestamp())),
            "to": str(ceil(self.range_of(item).end.timestamp())),
            "opts_json": opts_json,
            "color": query.color_of(item["opts"]),
            "period_label": timerange.PRESETS.get(item["period"], ""),
        }
        if item["project"] and not scope:
            return {**out, "template": "dashboards/w/_gone.html", "x": {}}
        x = getattr(self, f"_{item['type']}", self._from_stats)(item)
        if item["type"] == "chart" and not item["title"]:
            out["heading"] = query.title(item["opts"])
        if item["type"] == "trend" and not item["title"]:
            out["heading"] = x["trend"]["title"]
        return {**out, "x": x}

    def _from_stats(self, item) -> dict:
        return self.stats(item)

    def _window(self, item):
        rng = self.range_of(item)
        return self._runs(item["project"]).filter(created_at__gte=rng.start, created_at__lt=rng.end)

    def _chart(self, item) -> dict:
        return query.build(self._scope(item["project"]), self.range_of(item), item["opts"], item["project"])

    def _running(self, item) -> dict:
        active = [Run.Status.QUEUED, Run.Status.RUNNING]
        return {
            "rows": self._runs(item["project"]).filter(status__in=active).select_related("project").order_by("pk")[:20]
        }

    def _templates(self, item) -> dict:
        from playbooks.models import Template

        used = (
            self._window(item).filter(template__isnull=False).values("template").annotate(n=Count("id")).order_by("-n")
        )
        order = [u["template"] for u in used[:ROWS]]
        qs = Template.objects.filter(project__in=self._scope(item["project"])).select_related("project", "inventory")
        found = {t.pk: t for t in qs.filter(pk__in=order)}
        rows = [found[pk] for pk in order if pk in found]
        if len(rows) < ROWS:
            rows += list(qs.exclude(pk__in=order).order_by("name")[: ROWS - len(rows)])
        may = {p.pk: can(self.user, p, "run") for p in {t.project for t in rows}}
        return {"rows": [{"t": t, "may_run": may[t.project_id]} for t in rows]}

    def _slow(self, item) -> dict:
        rows = list(
            self._window(item)
            .filter(template__isnull=False, started_at__isnull=False, finished_at__isnull=False)
            .values("template_name", "project__slug", "project__name")
            .annotate(avg=Avg(F("finished_at") - F("started_at")), n=Count("id"))
            .order_by("-avg")[:ROWS]
        )
        top = max((r["avg"].total_seconds() for r in rows), default=0) or 1
        for r in rows:
            r["w"] = round(100 * r["avg"].total_seconds() / top)
        return {"rows": rows}

    def _drift(self, item) -> dict:
        from schedules.views import drift_rows

        rows = []
        for p in self._scope(item["project"]):
            rows += [{**r, "project": p} for r in drift_rows(p) if r["state"] == "drift"]
        return {"rows": rows[:20]}

    def _schedules(self, item) -> dict:
        from schedules.models import Schedule

        qs = Schedule.objects.filter(project__in=self._scope(item["project"]), enabled=True, next_run_at__isnull=False)
        return {"rows": qs.select_related("template", "project").order_by("next_run_at")[:ROWS]}

    def _approvals(self, item) -> dict:
        from workflows.models import StepRun

        qs = StepRun.objects.filter(wrun__project__in=self._scope(item["project"]), status=StepRun.Status.WAITING)
        return {"rows": qs.select_related("wrun__project").order_by("started_at")[:ROWS]}

    def _projects(self, item) -> dict:
        return {"rows": self._scope(item["project"])[:50]}

    def _note(self, item) -> dict:
        return {}
