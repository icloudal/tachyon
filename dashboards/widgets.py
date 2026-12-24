"""Widgets of the overview: catalog, check of the saved layout and the data for it

A layout is a list of widgets in their order, each with width (of 24 columns) and height (in grid rows). Data only
ever comes from projects the person may see now, no matter what is saved"""

import json
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from math import ceil
from secrets import token_hex

from django.core.exceptions import ValidationError
from django.db.models import Avg, Count, F, Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from dashboards import query
from projects.permissions import can, visible_projects
from runs.models import Run
from ui import dashboard, timerange

# Fine grid: 24 columns, rows of 16 px plus a 12 px gap
COLUMNS = 24
# Smallest size (columns, rows) when dragging, so that a chart stays readable; else that of the widget applies
VISUAL_MIN = {
    "number": (3, 4), "gauge": (3, 5), "donut": (4, 6), "ranking": (4, 5),
    "line": (4, 6), "area": (4, 6), "bars": (4, 6),
    "heatmap": (8, 8), "timeline": (6, 6), "table": (8, 6),
}  # fmt: skip
MIN_W, MIN_H, MAX_H, MAX_Y = 4, 6, 40, 1998
MAX_WIDGETS = 24
MAX_TITLE, MAX_TEXT = 80, 2000
# Rows in lists; the page shows as many of them as fit into the widget (dashboard.js)
ROWS = 20
CARDS = 40


@dataclass(frozen=True)
class Widget:
    title: str
    text: str
    icon: str
    w: int
    h: int
    min_w: int = MIN_W
    min_h: int = MIN_H


CATALOG: dict[str, Widget] = {
    "overview": Widget(
        gettext_lazy("Success rate and counts"),
        gettext_lazy("Ring, jobs per status and comparison with the previous period"),
        "check", 24, 10, 10, 8,
    ),
    "rate": Widget(gettext_lazy("Success rate"), gettext_lazy("Only the ring"), "check", 6, 10, 3, 6),
    "counts": Widget(gettext_lazy("Jobs per status"), gettext_lazy("Six counters"), "list", 12, 8, 6, 6),
    "trend": Widget(
        gettext_lazy("Success rate over time"), gettext_lazy("Curve over the period"), "drift", 24, 10, 6, 7
    ),
    "volume": Widget(
        gettext_lazy("Number of jobs"), gettext_lazy("Bars: successful and failed"), "sliders", 12, 10, 6, 7
    ),
    "fix": Widget(
        gettext_lazy("Fix first"),
        gettext_lazy("Job templates whose last job failed"),
        "alert", 12, 16, 5, 6,
    ),
    "hosts": Widget(
        gettext_lazy("Hosts with the most errors"), gettext_lazy("Ranking for the period"), "server", 8, 10
    ),
    "recent": Widget(gettext_lazy("Latest jobs"), gettext_lazy("The newest jobs with status"), "play", 12, 16, 6),
    "running": Widget(
        gettext_lazy("Running jobs"), gettext_lazy("Running and queued jobs"), "rotate", 8, 10
    ),
    "templates": Widget(
        gettext_lazy("Quick start"),
        gettext_lazy("The most used job templates with check mode and Apply"),
        "play", 12, 12, 6,
    ),
    "slow": Widget(
        gettext_lazy("Longest jobs"), gettext_lazy("Average duration per job template"), "clock", 8, 10
    ),
    "drift": Widget(
        gettext_lazy("Drift"), gettext_lazy("Hosts that differ from the playbook"), "drift", 12, 10
    ),
    "schedules": Widget(
        gettext_lazy("Next schedules"), gettext_lazy("Next scheduled starts"), "calendar", 8, 10
    ),
    "approvals": Widget(
        gettext_lazy("Open approvals"), gettext_lazy("Workflows waiting for a decision"), "lock", 8, 8
    ),
    "cards": Widget(
        gettext_lazy("Kanban: open cards"), gettext_lazy("Overdue first, then by due date and priority"),
        "kanban", 12, 12,
    ),
    "projects": Widget(gettext_lazy("Your projects"), gettext_lazy("List with description"), "folder", 24, 8),
    "note": Widget(
        gettext_lazy("Note"), gettext_lazy("Your own text, for example links or rules"), "edit", 8, 8, 3, 4
    ),
}  # fmt: skip

CHART = Widget(
    gettext_lazy("Custom chart"),
    gettext_lazy("Choose metric, grouping and display freely"),
    "sliders",
    12,
    10,
)
CATALOG["chart"] = CHART
# Built-in widgets with a color to choose. For the others every color has a meaning (status) or there is none
COLORED = ("note", "slow")


# Without a period: they always show the current state
NO_PERIOD = {"running", "drift", "schedules", "approvals", "cards", "projects", "note"}


def clean_widget(raw) -> dict:
    if not isinstance(raw, dict) or raw.get("type") not in CATALOG:
        raise ValidationError(_("Unknown widget"))
    spec = CATALOG[raw["type"]]

    def number(value, low, high, default):
        if isinstance(value, bool) or not isinstance(value, int | str) or not str(value).isdigit():
            return default
        return min(high, max(low, int(value)))

    project = number(raw.get("project") or "", 1, 2**62, None)
    opts = _clean_opts(raw)
    min_w, min_h = VISUAL_MIN.get(opts.get("visual"), (spec.min_w, spec.min_h))
    return {
        "type": raw["type"],
        "w": number(raw.get("w"), min_w, COLUMNS, spec.w),
        "h": number(raw.get("h"), min_h, MAX_H, spec.h),
        # Place in the grid. Without one, the first free place from the top left
        "x": number(raw.get("x"), 0, COLUMNS - 1, None),
        "y": number(raw.get("y"), 0, MAX_Y, None),
        "title": str(raw.get("title") or "").strip()[:MAX_TITLE],
        "project": project,
        "text": str(raw.get("text") or "")[:MAX_TEXT] if raw["type"] == "note" else "",
        "period": raw["period"] if raw.get("period") in timerange.PRESETS and raw["type"] not in NO_PERIOD else "",
        "opts": opts,
    }


def _clean_opts(raw: dict) -> dict:
    if raw["type"] == "chart":
        return query.clean_opts(raw.get("opts"))
    opts = raw.get("opts")
    color = opts.get("color") if isinstance(opts, dict) else None
    return {"color": color} if raw["type"] in COLORED and isinstance(color, str) and color in query.COLORS else {}


def clean_layout(raw: str) -> list[dict]:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError(_("The layout could not be read")) from exc
    if not isinstance(data, list):
        raise ValidationError(_("The layout could not be read"))
    if len(data) > MAX_WIDGETS:
        raise ValidationError(_("At most %(n)s widgets per dashboard") % {"n": MAX_WIDGETS})
    return place([clean_widget(w) for w in data])


def place(items: list[dict]) -> list[dict]:
    """Sort by the place in the grid. If one is missing or two overlap, the page arranges them itself"""
    taken: set[tuple[int, int]] = set()
    for i in items:
        if i["x"] is None or i["y"] is None or i["x"] + i["w"] > COLUMNS:
            break
        cells = {(x, y) for x in range(i["x"], i["x"] + i["w"]) for y in range(i["y"], i["y"] + i["h"])}
        if cells & taken:
            break
        taken |= cells
    else:
        return sorted(items, key=lambda i: (i["y"], i["x"]))
    return [{**i, "x": None, "y": None} for i in items]


class Builder:
    """Builds the widgets of a page; key figures are calculated only once per project filter"""

    def __init__(self, user, rng, focus=None):
        """focus: project filter of the dashboard. A widget with its own project keeps it"""
        self.user, self.rng, self.focus = user, rng, focus
        self._stats: dict[tuple, dict] = {}
        self._seen: Counter = Counter()
        self._may: dict[int, bool] = {}

    @cached_property
    def projects(self) -> list:
        return list(visible_projects(self.user).order_by("name"))

    def _scope(self, project_id) -> list:
        return [p for p in self.projects if project_id is None or p.pk == project_id]

    def _runs(self, project_id):
        return Run.objects.filter(project__in=self._scope(project_id))

    def range_of(self, item):
        """Own period of the widget, else that of the dashboard"""
        return timerange.resolve({"period": item["period"]})[0] if item["period"] else self.rng

    def stats(self, item) -> dict:
        key = (item["project"], item["period"])
        if key not in self._stats:
            self._stats[key] = dashboard.build(self._runs(item["project"]), self.range_of(item))
        return self._stats[key]

    def build_all(self, items: list[dict], lead: str = "1") -> list[dict]:
        """All widgets of a dashboard, with colors that do not repeat"""
        colors = query.auto_colors([(i["type"], i["opts"]) for i in items], lead)
        return [self.build(i, c) for i, c in zip(items, colors, strict=True)]

    def _look(self, opts: dict) -> str:
        """Display: chosen or in turn, so that equal chart types on a dashboard look different"""
        visual = opts.get("visual")
        count = query.LOOKS.get(visual, 1)
        turn = self._seen[visual] % count + 1
        self._seen[visual] += 1
        return str(min(int(opts.get("look") or turn), count))

    def build(self, item: dict, color: str = "", turn: int = 0) -> dict:
        spec = CATALOG[item["type"]]
        own_project = item["project"]
        if self.focus and own_project is None:
            item = {**item, "project": self.focus.pk}
        opts_json = json.dumps(item["opts"])
        if turn:  # loaded individually: the ordinal position of the chart of this type on the dashboard
            self._seen[item["opts"].get("visual")] = turn - 1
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
            "project_name": scope[0].name if own_project and scope else "",
            "template": f"dashboards/w/{item['type']}.html",
            "from": str(int(self.range_of(item).start.timestamp())),
            "to": str(ceil(self.range_of(item).end.timestamp())),
            "opts_json": opts_json,
            "color": color,
            "col": item["x"],
            "row": item["y"],
            # For the editor: which rule applies for the automatic color
            "auto": query.auto_rule(item["type"], item["opts"]),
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

    def _cards(self, item) -> dict:
        from board.models import Card

        today = timezone.localdate()
        qs = Card.objects.filter(project__in=self._scope(item["project"])).exclude(column=Card.Column.DONE)
        n = qs.aggregate(open=Count("id"), late=Count("id", filter=Q(due__lt=today)))
        rows = qs.select_related("project", "assignee").order_by(F("due").asc(nulls_last=True), "priority", "pk")
        return {
            "rows": [{"c": c, "may_edit": self._may_run(c.project)} for c in rows[:CARDS]],
            "open": n["open"],
            "late": n["late"],
            "hidden": max(0, n["open"] - CARDS),
        }

    def _may_run(self, project) -> bool:
        if project.pk not in self._may:
            self._may[project.pk] = can(self.user, project, "run")
        return self._may[project.pk]

    def _projects(self, item) -> dict:
        return {"rows": self._scope(item["project"])[:50]}

    def _note(self, item) -> dict:
        return {}
