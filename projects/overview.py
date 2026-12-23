"""Projektliste als Karten und Startseite eines Projekts mit den Widgets der Dashboards, nur für dieses Projekt"""

from datetime import timedelta

from django.db.models import Count, F, OuterRef, Subquery, Window
from django.db.models.functions import RowNumber
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential
from dashboards import query
from dashboards.catalog import chart, widget
from dashboards.views import pick_range
from dashboards.widgets import Builder, clean_widget
from hosts.models import HostResult
from inventories.models import Inventory
from playbooks.models import Template
from projects.permissions import can
from repos.models import Repository
from runs.models import Run

RECENT = 14  # so viele Jobs zeigt der kleine Verlauf auf einer Karte
DAYS = 30
BAD = (Run.Status.FAILED, Run.Status.ERROR)


def _counts(model, projects) -> dict[int, int]:
    rows = model.objects.filter(project__in=projects).order_by().values("project").annotate(n=Count("pk"))
    return {r["project"]: r["n"] for r in rows}


def _hosts(projects) -> dict[int, int]:
    rows = HostResult.objects.filter(project__in=projects).order_by().values("project")
    return {r["project"]: r["n"] for r in rows.annotate(n=Count("host", distinct=True))}


def cards(projects) -> list[dict]:
    """Pro Projekt der letzte Job, die letzten Ergebnisse, Fehler der letzten 7 Tage und der Umfang"""
    now = timezone.now()
    last = Run.objects.filter(project=OuterRef("pk")).order_by("-pk").values("pk")[:1]
    projects = list(projects.annotate(last_run_id=Subquery(last)).order_by("name"))
    latest = Run.objects.in_bulk([p.last_run_id for p in projects if p.last_run_id])
    row = Window(RowNumber(), partition_by=[F("project_id")], order_by=F("pk").desc())
    recent: dict[int, list] = {}
    window = Run.objects.filter(project__in=projects, created_at__gte=now - timedelta(days=DAYS))
    for r in window.annotate(row=row).filter(row__lte=RECENT).only("pk", "project_id", "status").order_by("pk"):
        recent.setdefault(r.project_id, []).append(r)
    week = Run.objects.filter(project__in=projects, status__in=BAD, created_at__gte=now - timedelta(days=7))
    failed = {r["project"]: r["n"] for r in week.order_by().values("project").annotate(n=Count("pk"))}
    hosts, templates = _hosts(projects), _counts(Template, projects)
    return [
        {
            "p": p,
            "last": latest.get(p.last_run_id),
            "recent": recent.get(p.pk, []),
            "failed": failed.get(p.pk, 0),
            "hosts": hosts.get(p.pk, 0),
            "templates": templates.get(p.pk, 0),
        }
        for p in projects
    ]


def _layout() -> list[dict]:
    return [
        chart(3, 4, "number", "jobs"),
        chart(3, 4, "gauge", "rate"),
        chart(3, 4, "number", "failed"),
        chart(3, 4, "number", "avg"),
        chart(8, 5, "bars", "jobs", "status"),
        widget("fix", 4, 5),
        widget("recent", 8, 6),
        widget("schedules", 4, 6),
        widget("drift", 4, 5),
        widget("approvals", 4, 5),
        widget("cards", 4, 5),
    ]


def _parts(project) -> list[dict]:
    """Woraus das Projekt besteht: Anzahl und Weg dorthin"""
    one = [project]
    items = (
        ("playbooks:list", "doc", _("Job-Templates"), _counts(Template, one)),
        ("hosts:list", "monitor", _("Hosts"), _hosts(one)),
        ("inventories:list", "server", _("Inventories"), _counts(Inventory, one)),
        ("repos:list", "git", _("Repositories"), _counts(Repository, one)),
        ("credentials:list", "key", _("Credentials"), _counts(Credential, one)),
    )
    out = [
        {"url": reverse(name, args=[project.slug]), "icon": icon, "label": label, "n": found.get(project.pk, 0)}
        for name, icon, label, found in items
    ]
    members = {"icon": "users", "label": _("Mitglieder"), "n": project.memberships.count()}
    return [*out, {**members, "url": reverse("projects:members", args=[project.slug])}]


def page(request, project):
    from ui import onboarding, timerange

    rng, range_error = pick_range(request)
    may_edit = can(request.user, project, "edit")
    has_jobs = project.runs.exists()
    builder = Builder(request.user, rng)
    items = [{**clean_widget(w), "project": project.pk} for w in _layout()] if has_jobs else []
    return render(
        request,
        "projects/overview.html",
        {
            "project": project,
            "parts": _parts(project),
            "steps": onboarding.for_project(project) if may_edit and not has_jobs else None,
            "has_jobs": has_jobs,
            "widgets": builder.build_all(items, query.AUTO_COLORS[0]),
            "color": query.AUTO_COLORS[0],
            "may_manage": can(request.user, project, "manage_members"),
            "rng": rng,
            "range_error": range_error,
            "range_input": {k: request.GET.get(k, "")[:16] for k in ("von", "bis")} if range_error else None,
            "presets": timerange.PRESETS,
            "today": timezone.localdate(),
        },
    )
