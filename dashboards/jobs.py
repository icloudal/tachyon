"""Jobs hinter einem Diagramm: Liste über alle sichtbaren Projekte mit den Filtern aus der Adresse"""

import csv
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.db.models.functions import ExtractHour, ExtractIsoWeekDay
from django.http import StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dates import WEEKDAYS
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from audit.views import _cell
from projects.permissions import visible_projects
from runs.listing import COLUMNS
from runs.models import Run
from ui import sorting
from ui.templatetags.ui import duration

PAGE = 200
SORT = {k: v for k, v in COLUMNS.items() if k != "inventory"}
SORT["projekt"] = (sorting.natural("project__name"), False)
EXPORT_MAX = 50_000
TEXTS = ("status", "mode", "template", "inventory", "host", "user", "tq", "iq", "hq")
NUMBERS = {"from": (0, 2**33), "to": (0, 2**33), "project": (1, 2**62), "wd": (1, 7), "h": (0, 23)}


class _Echo:
    def write(self, value):
        return value


def csv_response(rows, name: str) -> StreamingHttpResponse:
    """CSV mit BOM (Excel erkennt sonst kein UTF-8); Zellen, die Excel als Formel läse, werden entschärft"""
    writer = csv.writer(_Echo())

    def lines():
        yield "\ufeff"
        for row in rows:
            yield writer.writerow([_cell(v) for v in row])

    response = StreamingHttpResponse(lines(), content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response["Content-Disposition"] = f'attachment; filename="tachyon-{name}-{stamp}.csv"'
    return response


def read(params) -> dict:
    out = {k: params[k].strip()[:255] for k in TEXTS if params.get(k, "").strip()}
    for key, (low, high) in NUMBERS.items():
        raw = params.get(key, "")
        if raw.isdigit() and low <= int(raw) <= high:
            out[key] = int(raw)
    out.update({k: 1 for k in ("bad", "changed") if params.get(k) == "1"})
    return out


def _time(epoch: int) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.get_current_timezone())


def select(user, f: dict):
    qs = Run.objects.filter(project__in=visible_projects(user))
    simple = {
        "status": "status", "mode": "mode", "template": "template_name", "inventory": "inventory_name",
        "tq": "template_name__icontains", "iq": "inventory_name__icontains", "project": "project_id",
    }  # fmt: skip
    qs = qs.filter(**{field: f[k] for k, field in simple.items() if k in f})
    if "from" in f:
        qs = qs.filter(created_at__gte=_time(f["from"]))
    if "to" in f:
        qs = qs.filter(created_at__lt=_time(f["to"]))
    if "user" in f:
        qs = qs.filter(created_by=None) if f["user"] == "-" else qs.filter(created_by__username=f["user"])
    tz = timezone.get_current_timezone()
    if "wd" in f:
        qs = qs.annotate(wd=ExtractIsoWeekDay("created_at", tzinfo=tz)).filter(wd=f["wd"])
    if "h" in f:
        qs = qs.annotate(hour=ExtractHour("created_at", tzinfo=tz)).filter(hour=f["h"])
    # Host-Bedingungen in einem Filter: derselbe Host muss alle erfüllen
    host = {}
    if "host" in f:
        host["host_results__host"] = f["host"]
    if "hq" in f:
        host["host_results__host__icontains"] = f["hq"]
    if "changed" in f:
        host["host_results__changed__gt"] = 0
    if "bad" in f:
        if host:
            host["host_results__state__in"] = ["failed", "unreachable"]
        else:
            qs = qs.filter(status__in=[Run.Status.FAILED, Run.Status.ERROR])
    if host:
        qs = qs.filter(pk__in=Run.objects.filter(**host).values("pk"))
    return qs.order_by("-created_at", "-id")


def _chips(f: dict, projects: dict, params) -> list[dict]:
    names = {
        "status": _("Status"), "mode": _("Modus"), "template": _("Job-Template"), "inventory": _("Inventory"),
        "host": _("Host"), "user": _("Gestartet von"), "tq": _("Job-Template enthält"), "iq": _("Inventory enthält"),
        "hq": _("Host enthält"), "project": _("Projekt"), "wd": _("Wochentag"), "h": _("Stunde"),
    }  # fmt: skip
    out = []
    for key, value in f.items():
        if key in ("from", "to"):
            continue
        rest = params.copy()
        rest.pop(key, None)
        rest.pop("format", None)
        if key == "status" and value in Run.Status.values:
            value = Run.Status(value).label
        elif key == "mode" and value in Run.Mode.values:
            value = Run.Mode(value).label
        elif key == "project":
            value = projects.get(value, "–")
        elif key == "wd":
            value = WEEKDAYS[value - 1]
        elif key == "h":
            value = f"{value:02d}:00"
        elif key == "user" and value == "-":
            value = _("Automatisch")
        text = {"bad": _("Nur mit Fehlern"), "changed": _("Nur mit Änderungen")}.get(key)
        out.append({"name": "" if text else names[key], "value": text or value, "without": rest.urlencode()})
    return out


@login_required
@require_GET
def job_list(request):
    f = read(request.GET)
    order = sorting.Sorting(SORT, request.GET)
    qs = order.order(select(request.user, f))
    if request.GET.get("format") == "csv":
        head = [
            _("Job"), _("Gestartet"), _("Projekt"), _("Job-Template"), _("Inventory"), _("Von"), _("Modus"), _("Dauer"),
            _("Status"),
        ]  # fmt: skip
        rows = (
            [
                r.pk, f"{timezone.localtime(r.created_at):%Y-%m-%d %H:%M:%S}", r.project.name, r.template_name,
                r.inventory_name, r.created_by.get_username() if r.created_by else "", r.mode, duration(r.duration),
                r.status,
            ]
            for r in qs.select_related("project", "created_by").defer("stats", "timeline")[:EXPORT_MAX].iterator()
        )  # fmt: skip
        return csv_response(_chain(head, rows), "jobs")
    params = request.GET.copy()
    params["format"] = "csv"
    runs = list(qs.select_related("project", "created_by").defer("timeline")[: PAGE + 1])
    projects = {r.project_id: r.project.name for r in runs}
    if "project" in f and f["project"] not in projects:
        projects.update(visible_projects(request.user).filter(pk=f["project"]).values_list("pk", "name"))
    return render(
        request,
        "dashboards/jobs.html",
        {
            "runs": runs[:PAGE],
            "more": len(runs) > PAGE,
            "page_size": PAGE,
            "sorting": order.shown(runs),
            "chips": _chips(f, projects, request.GET),
            "start": _time(f["from"]) if "from" in f else None,
            "end": _time(f["to"]) if "to" in f else None,
            "csv_query": params.urlencode(),
        },
    )


def _chain(head, rows):
    yield head
    yield from rows
