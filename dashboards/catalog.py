"""Choices for "Add widget" and the templates for new dashboards, ordered by the question they answer"""

import json
from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

from dashboards import query
from dashboards.widgets import CATALOG, clean_widget

TOPICS = {
    "errors": (_("Errors"), _("Sources of errors and where they concentrate")),
    "success": (_("Success and status"), _("Reliability of jobs")),
    "time": (_("Duration and waiting time"), _("Run times and how they develop")),
    "hosts": (_("Hosts"), _("Servers that stand out")),
    "activity": (_("Activity"), _("Usage by time and person")),
    "control": (_("Control"), _("Schedules, drift and approvals")),
    "other": (_("Text and projects"), _("Your own notes and an overview")),
}
# Built-in widgets (not charts from the chart builder): topic
WIDGET_TOPICS = {
    "fix": "errors", "overview": "success", "rate": "success", "counts": "success", "trend": "success",
    "volume": "success", "slow": "time", "hosts": "hosts", "recent": "activity", "running": "activity",
    "templates": "activity", "drift": "control", "schedules": "control", "approvals": "control",
    "cards": "control",
    "projects": "other", "note": "other",
}  # fmt: skip


@dataclass(frozen=True)
class Preset:
    topic: str
    title: str
    text: str
    w: int
    h: int
    opts: dict


def _p(topic, title, text, w, h, visual, metric, group="", **more) -> Preset:
    """Size in twelfths of the width, the grid is twice as fine"""
    return Preset(
        topic, title, text, 2 * w, 2 * h, query.clean_opts({"visual": visual, "metric": metric, "group": group, **more})
    )


# Ordinary "custom charts" with suitable settings, freely changeable afterwards
PRESETS = [
    _p("errors", _("Number: errors"), _("Number of failed jobs"), 3, 3, "number", "failed"),
    _p(
        "errors",
        _("Errors over time"),
        _("Development per day, by job template"),
        6,
        5,
        "bars",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Errors per job template"),
        _("Job templates with the most failures"),
        4,
        5,
        "ranking",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Errors per inventory"),
        _("Inventories with the most failures"),
        4,
        5,
        "ranking",
        "failed",
        "inventory",
    ),
    _p("errors", _("Errors per project"), _("Projects with the most failures"), 4, 5, "ranking", "failed", "project"),
    _p(
        "errors",
        _("Errors by person"),
        _("Failed jobs per person. “Automatic” means schedules and webhooks"),
        4,
        5,
        "ranking",
        "failed",
        "user",
    ),
    _p(
        "errors",
        _("Share of errors"),
        _("Distribution of failures across job templates"),
        4,
        5,
        "donut",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Failures by weekday and hour"),
        _("Clusters by time of day, for example during backups"),
        8,
        5,
        "heatmap",
        "failed",
    ),
    _p(
        "success",
        _("Gauge: success rate"),
        _("At a glance: good, medium or bad"),
        3,
        4,
        "gauge",
        "rate",
        warn=80,
        crit=50,
    ),
    _p(
        "success",
        _("Number: success rate"),
        _("Rate compared with the previous period"),
        3,
        3,
        "number",
        "rate",
        warn=80,
        crit=50,
    ),
    _p(
        "success",
        _("Jobs by status"),
        _("Successful, failed and canceled per day"),
        6,
        5,
        "bars",
        "jobs",
        "status",
    ),
    _p("success", _("Status as a ring"), _("Share of each status in the period"), 4, 5, "donut", "jobs", "status"),
    _p(
        "success",
        _("Status history per job template"),
        _("Point in time from which a template fails"),
        8,
        5,
        "timeline",
        "jobs",
        "template",
        top=10,
    ),
    _p(
        "success",
        _("Success rate per job template"),
        _("Reliability of job templates compared"),
        4,
        5,
        "ranking",
        "rate",
        "template",
        top=10,
    ),
    _p(
        "success",
        _("Success rate per inventory"),
        _("Stability of environments compared"),
        4,
        5,
        "ranking",
        "rate",
        "inventory",
        top=10,
    ),
    _p(
        "success",
        _("Success rate per project over time"),
        _("Compare projects over time"),
        6,
        5,
        "line",
        "rate",
        "project",
    ),
    _p(
        "success",
        _("Key figures per job template"),
        _("Table with jobs, errors, rate and duration"),
        8,
        6,
        "table",
        "jobs",
        "template",
        top=10,
    ),
    _p("time", _("Number: average duration"), _("Average duration of a job"), 3, 3, "number", "avg"),
    _p("time", _("Average duration over time"), _("How the duration develops over time"), 6, 5, "area", "avg"),
    _p(
        "time",
        _("Duration per job template over time"),
        _("How the duration develops per job template"),
        6,
        5,
        "line",
        "avg",
        "template",
    ),
    _p(
        "time",
        _("Longest job per job template"),
        _("Find outliers, such as hanging hosts"),
        4,
        5,
        "ranking",
        "max",
        "template",
    ),
    _p(
        "time",
        _("Run time per inventory"),
        _("Distribution of the total run time"),
        4,
        5,
        "ranking",
        "sum",
        "inventory",
    ),
    _p("time", _("Waiting time over time"), _("More workers help when the waiting time rises"), 6, 5, "line", "wait"),
    _p("time", _("Number: waiting time"), _("Average wait before the start"), 3, 3, "number", "wait"),
    _p(
        "hosts",
        _("Errors per host"),
        _("Hosts with the most frequent failures"),
        4,
        5,
        "ranking",
        "failed",
        "host",
        top=10,
    ),
    _p(
        "hosts",
        _("Changes per host"),
        _("Hosts with the most changes"),
        4,
        5,
        "ranking",
        "changed",
        "host",
        top=10,
    ),
    _p("hosts", _("Changes over time"), _("Number of changes per day"), 6, 5, "bars", "changed"),
    _p(
        "hosts",
        _("Status history per host"),
        _("Point in time from which a host has failures"),
        8,
        5,
        "timeline",
        "jobs",
        "host",
        top=10,
    ),
    _p(
        "hosts",
        _("Success rate per host"),
        _("Reliability of hosts compared"),
        4,
        5,
        "ranking",
        "rate",
        "host",
        top=10,
    ),
    _p(
        "hosts",
        _("Key figures per host"),
        _("Table with jobs, errors, rate and duration"),
        8,
        6,
        "table",
        "jobs",
        "host",
        top=20,
    ),
    _p("activity", _("Number: jobs"), _("Number of jobs compared with the previous period"), 3, 3, "number", "jobs"),
    _p(
        "activity",
        _("Jobs per project over time"),
        _("Usage per project over time"),
        6,
        5,
        "area",
        "jobs",
        "project",
    ),
    _p(
        "activity",
        _("Most used job templates"),
        _("Ranking by number of jobs"),
        4,
        5,
        "ranking",
        "jobs",
        "template",
        top=10,
    ),
    _p("activity", _("Share per project"), _("How jobs are spread across projects"), 4, 5, "donut", "jobs", "project"),
    _p("activity", _("Jobs per person"), _("People, schedules and webhooks"), 4, 5, "ranking", "jobs", "user"),
    _p(
        "activity",
        _("Jobs by weekday and hour"),
        _("Find quiet times for maintenance"),
        8,
        5,
        "heatmap",
        "jobs",
    ),
    _p("control", _("Check mode and Apply"), _("Ratio of checks to real runs"), 4, 5, "donut", "jobs", "mode"),
    _p(
        "control",
        _("Check mode and Apply over time"),
        _("Apply changes servers, check mode only shows what would change"),
        6,
        5,
        "bars",
        "jobs",
        "mode",
    ),
    _p(
        "control",
        _("Apply per person"),
        _("Jobs with changes per person"),
        4,
        5,
        "ranking",
        "jobs",
        "user",
        mode="run",
    ),
]
BY_TITLE = {(p.opts["visual"], p.opts["metric"], p.opts["group"], p.opts["mode"]): p for p in PRESETS}


def groups(one_project=False) -> list[dict]:
    """Everything that can be added, by topic. one_project: without comparisons between projects"""
    out = []
    for key, (title, text) in TOPICS.items():
        items = [
            {"type": k, "w": s.w, "h": s.h, "title": s.title, "text": s.text, "icon": s.icon}
            for k, s in CATALOG.items()
            if WIDGET_TOPICS.get(k) == key and not (one_project and k == "projects")
        ]
        items += [
            {"type": "chart", "w": p.w, "h": p.h, "title": p.title, "text": p.text, "visual": p.opts["visual"],
             "name": name(p),
             "opts": json.dumps(p.opts)}
            for p in PRESETS
            if p.topic == key and not (one_project and p.opts["group"] == "project")
        ]  # fmt: skip
        out.append({"key": key, "title": title, "text": text, "items": items})
    return out


# ---------------------------------------------------------------- Templates for new dashboards


def name(preset) -> str:
    """Title of the widget. "Number: jobs" is only shown in the catalog, on the dashboard the metric is enough
    (automatic)"""
    return "" if preset.opts["visual"] in ("number", "gauge") else str(preset.title)


def chart(w, h, visual, metric, group="", mode=""):
    p = BY_TITLE[visual, metric, group, mode]
    return {"type": "chart", "w": 2 * w, "h": 2 * h, "title": name(p), "opts": p.opts}


def widget(kind, w, h):
    return {"type": kind, "w": 2 * w, "h": 2 * h}


# Sizes in twelfths: every row adds up to 12, so that nothing stays empty
TEMPLATES = {
    "overview": (
        _("Overview"),
        _("The essentials in one picture, for every day"),
        lambda: [
            # How is it going?
            chart(3, 4, "number", "jobs"),
            chart(3, 4, "gauge", "rate"),
            chart(3, 4, "number", "failed"),
            chart(3, 4, "number", "avg"),
            chart(8, 5, "bars", "jobs", "status"),
            chart(4, 5, "donut", "jobs", "mode"),
            # What needs to be done?
            widget("fix", 4, 5),
            widget("running", 4, 5),
            widget("approvals", 4, 5),
            # Where does it hurt?
            chart(8, 5, "timeline", "jobs", "template"),
            widget("hosts", 4, 5),
            widget("recent", 8, 6),
            widget("schedules", 4, 6),
            widget("drift", 4, 5),
            chart(8, 5, "heatmap", "jobs"),
            widget("cards", 6, 5),
            widget("projects", 6, 5),
        ],
    ),
    "errors": (
        _("Errors"),
        _("Failures by job template, host and time"),
        lambda: [
            chart(3, 4, "number", "failed"),
            chart(3, 4, "gauge", "rate"),
            widget("hosts", 6, 4),
            chart(8, 5, "bars", "failed", "template"),
            chart(4, 5, "ranking", "failed", "template"),
            chart(8, 5, "timeline", "jobs", "template"),
            chart(4, 5, "ranking", "failed", "inventory"),
            widget("fix", 4, 5),
            chart(8, 5, "heatmap", "failed"),
        ],
    ),
    "hosts": (
        _("Hosts"),
        _("For server operations: state and changes per server"),
        lambda: [
            chart(8, 7, "timeline", "jobs", "host"),
            chart(4, 7, "ranking", "failed", "host"),
            chart(8, 5, "bars", "changed"),
            chart(4, 5, "ranking", "changed", "host"),
            chart(12, 7, "table", "jobs", "host"),
        ],
    ),
    "time": (
        _("Duration and waiting time"),
        _("Slow jobs and worker load"),
        lambda: [
            chart(8, 8, "line", "avg", "template"),
            chart(4, 4, "number", "avg"),
            chart(4, 4, "number", "wait"),
            chart(4, 5, "ranking", "max", "template"),
            chart(8, 5, "line", "wait"),
            chart(8, 5, "ranking", "sum", "inventory"),
            chart(4, 5, "number", "jobs"),
        ],
    ),
    "control": (
        _("Control"),
        _("Drift, approvals and changes per person"),
        lambda: [
            widget("drift", 6, 5),
            widget("approvals", 6, 5),
            chart(8, 5, "bars", "jobs", "mode"),
            chart(4, 5, "ranking", "jobs", "user", "run"),
            widget("schedules", 4, 5),
            widget("recent", 8, 5),
        ],
    ),
    "wall": (
        _("Wall screen"),
        _("Large numbers, fits full screen without scrolling"),
        lambda: [
            chart(4, 6, "gauge", "rate"),
            chart(8, 6, "bars", "jobs", "status"),
            chart(3, 4, "number", "jobs"),
            chart(3, 4, "number", "failed"),
            widget("running", 6, 4),
            chart(8, 5, "timeline", "jobs", "template"),
            chart(4, 5, "ranking", "failed", "template"),
        ],
    ),
    "empty": (_("Empty"), _("Put it together yourself"), lambda: []),
}


def template_layout(key: str) -> list[dict]:
    return [clean_widget(w) for w in TEMPLATES[key][2]()]


def standard() -> list[dict]:
    """The overview for everyone without their own home dashboard, in the language of the person"""
    return template_layout("overview")


def template_cards() -> list[dict]:
    """For the choice: every template with a small sketch of its layout"""
    out = []
    for key, (title, text, _layout) in TEMPLATES.items():
        blocks = [
            {"w": w["w"], "h": w["h"], "visual": w["opts"].get("visual"), "icon": CATALOG[w["type"]].icon}
            for w in template_layout(key)
        ]
        out.append({"key": key, "title": title, "text": text, "blocks": blocks})
    return out
