"""Jobs behind a chart: list across all visible projects with the filters from the address"""

import csv
from datetime import datetime, timedelta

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
from runs.bulk import runnable
from runs.listing import COLUMNS, FILTERS, PERIOD_LABELS, PERIODS, STATUS_LABELS
from runs.models import Run
from ui import sorting
from ui.templatetags.ui import duration

PAGE = 200
SORT = {k: v for k, v in COLUMNS.items() if k != "inventory"}
SORT["project"] = (sorting.natural("project__name"), False)
EXPORT_MAX = 50_000
TEXTS = ("status", "mode", "template", "inventory", "host", "user", "tq", "iq", "hq", "uq")
# These filters are in the bar above the list, the others come from charts and appear as chips
BAR = ("state", "period", "project", "mode", "tq", "iq", "hq", "uq")
NUMBERS = {"from": (0, 2**33), "to": (0, 2**33), "project": (1, 2**62), "wd": (1, 7), "h": (0, 23)}


class _Echo:
    def write(self, value):
        return value


def csv_response(rows, name: str) -> StreamingHttpResponse:
    """CSV with BOM (Excel does not recognize UTF-8 otherwise); cells that Excel would read as a formula are defused"""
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
    if FILTERS.get(params.get("state")):
        out["state"] = params["state"]
    # The exact period of a chart takes precedence
    if PERIODS.get(params.get("period")) and "from" not in out and "to" not in out:
        out["period"] = params["period"]
    return out


def _time(epoch: int) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.get_current_timezone())


def select(user, f: dict):
    qs = Run.objects.filter(project__in=visible_projects(user))
    simple = {
        "status": "status", "mode": "mode", "template": "template_name", "inventory": "inventory_name",
        "tq": "template_name__icontains", "iq": "inventory_name__icontains", "uq": "created_by__username__icontains",
        "project": "project_id",
    }  # fmt: skip
    qs = qs.filter(**{field: f[k] for k, field in simple.items() if k in f})
    if "state" in f:
        qs = qs.filter(status__in=FILTERS[f["state"]])
    if "period" in f:
        qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=PERIODS[f["period"]]))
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
    # Host conditions in one filter: the same host must meet all of them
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


def _chips(f: dict, params) -> list[dict]:
    names = {
        "status": _("Status"), "mode": _("Mode"), "template": _("Job template"), "inventory": _("Inventory"),
        "host": _("Host"), "user": _("Started by"), "wd": _("Weekday"), "h": _("Hour"),
    }  # fmt: skip
    out = []
    for key, value in f.items():
        if key in ("from", "to", *BAR):
            continue
        rest = params.copy()
        rest.pop(key, None)
        rest.pop("format", None)
        if key == "status" and value in Run.Status.values:
            value = Run.Status(value).label
        elif key == "wd":
            value = WEEKDAYS[value - 1]
        elif key == "h":
            value = f"{value:02d}:00"
        elif key == "user" and value == "-":
            value = _("Automatic")
        text = {"bad": _("Only with errors"), "changed": _("Only with changes")}.get(key)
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
            _("Job"), _("Started"), _("Project"), _("Job template"), _("Inventory"), _("From"), _("Mode"),
            _("Duration"), _("Status"),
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
    projects = list(visible_projects(request.user).order_by("name"))
    shown = {r.project_id for r in runs}
    bar = _bar(request.GET, f)
    return render(
        request,
        "dashboards/jobs.html",
        {
            "runs": runs[:PAGE],
            "more": len(runs) > PAGE,
            "page_size": PAGE,
            "sorting": order.shown(runs),
            "chips": _chips(f, request.GET),
            "projects": projects,
            "may_run": runnable(request.user, [p for p in projects if p.pk in shown]),
            "modes": Run.Mode.choices,
            "f": f,
            **bar,
            "start": _time(f["from"]) if "from" in f else None,
            "end": _time(f["to"]) if "to" in f else None,
            "csv_query": params.urlencode(),
        },
    )


def _bar(params, f: dict) -> dict:
    """Bar above the list: links for status and period, all other filters stay when searching"""
    rest = params.copy()
    rest.pop("format", None)

    def links(key, labels, drop=()):
        out = []
        for value, label in labels.items():
            q = rest.copy()
            for name in (key, *drop):
                q.pop(name, None)
            if value not in ("all", "always"):
                q[key] = value
            out.append((value, label, q.urlencode()))
        return out

    return {
        "statuses": links("state", STATUS_LABELS, ("status", "bad")),
        "periods": links("period", PERIOD_LABELS, ("from", "to")),
        "hidden": [(k, v) for k, v in rest.items() if v and k not in ("project", "mode", "tq", "iq", "hq", "uq")],
        "searching": any(k in f for k in ("project", "mode", "tq", "iq", "hq", "uq")),
        "period": "" if "from" in f or "to" in f else f.get("period", "always"),
        "state": "" if "status" in f or "bad" in f else f.get("state", "all"),
    }


def _chain(head, rows):
    yield head
    yield from rows
