"""Audit log: view, filter, export as CSV or JSON Lines.

Administrators see everything, owners see the log of their project. The export itself is logged."""

import csv
import io
import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import OuterRef, Subquery
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from audit.models import AuditEvent
from audit.record import record
from projects.models import Project
from projects.permissions import find, get_project_or_404
from ui import sorting

PAGE = 200
EXPORT_MAX = 100_000
_project_slug = Subquery(Project.objects.filter(pk=OuterRef("project_id")).values("slug")[:1])
COLUMNS = {
    "time": ("created_at", True),
    "user": (sorting.natural("actor_name"), False),
    "action": (sorting.natural("action"), False),
    "project": (sorting.natural(_project_slug), False),
    "target": (sorting.natural("target"), False),
    "ip": ("ip", False),
}


PERIODS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30), "90d": timedelta(days=90)}


def _filtered(request, project=None):
    qs = AuditEvent.objects.all()
    f = {k: request.GET.get(k, "").strip()[:100] for k in ("action", "user", "project", "period")}
    if project is not None:
        qs = qs.filter(project_id=project.pk)
        f["project"] = project.slug
    elif f["project"]:
        p = find(f["project"])
        qs = qs.filter(project_id=p.pk if p else -1)
    if f["action"]:
        qs = qs.filter(action__startswith=f["action"])
    if f["user"]:
        qs = qs.filter(actor_name__iexact=f["user"])
    if f["period"] not in PERIODS:
        f["period"] = ""
    if f["period"]:
        qs = qs.filter(created_at__gte=timezone.now() - PERIODS[f["period"]])
    return qs, f


def _choices(project=None) -> dict:
    """Choices for the filters: only people who appear in the visible part of the log"""
    qs = AuditEvent.objects.order_by()
    if project is not None:
        qs = qs.filter(project_id=project.pk)
    return {
        "people": sorted(set(qs.exclude(actor_name="").values_list("actor_name", flat=True).distinct()), key=str.lower),
        "actions": sorted(qs.values_list("action", flat=True).distinct()),
        "all_projects": [] if project is not None else Project.objects.order_by("name").values_list("slug", "name"),
    }


def _cell(value) -> str:
    """No formulas in Excel: cells that start with = + - @ get an apostrophe in front"""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _rows(qs, projects):
    for e in qs.iterator(2000):
        yield {
            "created_at": e.created_at.isoformat(),
            "actor": e.actor_name,
            "action": e.action,
            "project": projects.get(e.project_id, ""),
            "target": e.target,
            "ip": e.ip or "",
            "data": e.data,
        }


def _export(request, qs, fmt, project=None):
    record(
        "audit.export",
        actor=request.user,
        project=project,
        data={"format": fmt, "filter": {k: v for k, v in request.GET.items() if k != "format"}},
        request=request,
    )
    projects = dict(Project.objects.values_list("pk", "slug"))
    qs = qs[:EXPORT_MAX]
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    name = f"tachyon-audit-{project.slug + '-' if project else ''}{stamp}"
    if fmt == "csv":
        buf = io.StringIO()
        buf.write("\ufeff")  # BOM, so that Excel recognizes UTF-8
        w = csv.DictWriter(buf, fieldnames=["created_at", "actor", "action", "project", "target", "ip", "data"])
        w.writeheader()
        for row in _rows(qs, projects):
            w.writerow({k: _cell(v) for k, v in row.items()})
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{name}.csv"'
        return resp
    lines = (json.dumps(r, ensure_ascii=False) + "\n" for r in _rows(qs, projects))
    resp = StreamingHttpResponse(lines, content_type="application/x-ndjson; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{name}.jsonl"'
    return resp


def _view(request, project=None):
    qs, f = _filtered(request, project)
    fmt = request.GET.get("format", "")
    if fmt in ("csv", "jsonl"):
        return _export(request, qs, fmt, project)
    projects = dict(Project.objects.values_list("pk", "slug"))
    columns = {k: v for k, v in COLUMNS.items() if not (project and k == "project")}
    order = sorting.Sorting(columns, request.GET)
    events = list(order.order(qs)[:PAGE])
    for e in events:
        e.project_slug = projects.get(e.project_id, "")
    query = "&".join(f"{k}={v}" for k, v in f.items() if v and not (project and k == "project"))
    return render(
        request,
        "audit/list.html",
        {
            "project": project,
            "events": events,
            "f": f,
            "query": query,
            "sorting": order.shown(events),
            "page_size": PAGE,
            **_choices(project),
            "title": _("Audit log"),
            "periods": [
                ("", _("All")),
                ("24h", _("24 h")),
                ("7d", _("7 days")),
                ("30d", _("30 days")),
                ("90d", _("90 days")),
            ],
        },
    )


@login_required
@require_GET
def audit_list(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    return _view(request)


@login_required
@require_GET
def audit_project(request, slug):
    project = get_project_or_404(request.user, slug, "manage_members")
    return _view(request, project)
