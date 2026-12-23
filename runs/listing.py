"""Jobliste eines Projekts: Filter aus der Adresse und die gespeicherten Filter einer Person"""

from datetime import timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Case, CharField, DurationField, ExpressionWrapper, F, Func, IntegerField, Value, When
from django.db.models.functions import NullIf
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_GET, require_POST

from projects.permissions import can, get_project_or_404
from runs.models import Run, SavedFilter
from ui import sorting

PAGE = 200
MAX_SAVED = 20
FILTERS = {
    "alle": None,
    "laufend": [Run.Status.QUEUED, Run.Status.RUNNING],
    "fehler": [Run.Status.FAILED, Run.Status.ERROR],
    "erfolgreich": [Run.Status.SUCCESS],
}
STATUS_LABELS = {
    "alle": gettext_lazy("Alle"),
    "laufend": gettext_lazy("Laufend"),
    "fehler": gettext_lazy("Fehler"),
    "erfolgreich": gettext_lazy("Erfolgreich"),
}
PERIODS = {"heute": 1, "7-tage": 7, "30-tage": 30, "immer": None}
PERIOD_LABELS = {
    "heute": gettext_lazy("Heute"),
    "7-tage": gettext_lazy("7 Tage"),
    "30-tage": gettext_lazy("30 Tage"),
    "immer": gettext_lazy("Immer"),
}
DEFAULTS = {"status": "alle", "zeitraum": "7-tage"}
# Suchfelder: Name in der Adresse, Feld im Modell
TEXTS = {"tq": "template_name", "iq": "inventory_name", "hq": "host", "uq": "created_by__username"}

_host_count = Func(
    F("stats"),
    template="CASE WHEN jsonb_typeof(%(expressions)s) = 'object' "
    "THEN (SELECT COUNT(*) FROM jsonb_object_keys(%(expressions)s)) END",
    output_field=IntegerField(),
)
_started_by = Case(
    When(created_by__isnull=False, then=F("created_by__username")),
    When(schedule__isnull=False, then=Value(gettext_lazy("Zeitplan"), output_field=CharField())),
    output_field=CharField(),
)
# Sortierbare Spalten: Ausdruck, erster Klick absteigend? Auch für dashboards/jobs.py
COLUMNS = {
    "job": ("pk", True),
    "gestartet": ("created_at", True),
    "template": (sorting.natural("template_name"), False),
    "inventory": (sorting.natural("inventory_name"), False),
    "von": (sorting.natural(_started_by), False),
    "modus": ("mode", False),
    "dauer": (ExpressionWrapper(F("finished_at") - F("started_at"), output_field=DurationField()), True),
    "hosts": (NullIf(_host_count, Value(0)), True),
    "status": (sorting.status(), False),
}


def read(params) -> dict:
    """Nur bekannte Filter mit gültigen Werten; was dem Standard entspricht, fehlt nicht"""
    out = dict(DEFAULTS)
    for key, allowed in (("status", FILTERS), ("zeitraum", PERIODS)):
        if params.get(key) in allowed:
            out[key] = params[key]
    if params.get("mode") in Run.Mode.values:
        out["mode"] = params["mode"]
    for key in TEXTS:
        value = params.get(key, "").strip()[:100]
        if value:
            out[key] = value
    if sort := sorting.valid(COLUMNS, params.get("sort", "")):
        out["sort"] = sort
    return out


def query(f: dict) -> str:
    """Adresse des Filters ohne Standardwerte"""
    return urlencode({k: v for k, v in f.items() if DEFAULTS.get(k) != v})


def select(project, f: dict):
    qs = project.runs.select_related("created_by").defer("timeline")
    if FILTERS[f["status"]]:
        qs = qs.filter(status__in=FILTERS[f["status"]])
    if PERIODS[f["zeitraum"]]:
        qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=PERIODS[f["zeitraum"]]))
    if "mode" in f:
        qs = qs.filter(mode=f["mode"])
    for key in ("tq", "iq", "uq"):
        if key in f:
            qs = qs.filter(**{f"{TEXTS[key]}__icontains": f[key]})
    if "hq" in f:
        qs = qs.filter(pk__in=Run.objects.filter(project=project, host_results__host__icontains=f["hq"]).values("pk"))
    return qs


@login_required
@require_GET
def run_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    f = read(request.GET)
    current = query(f)
    saved = [
        {"pk": s.pk, "name": s.name, "query": s.query, "on": s.query == current}
        for s in SavedFilter.objects.filter(user=request.user, project=project)
    ]
    order = sorting.Sorting(COLUMNS, request.GET, base=query({k: v for k, v in f.items() if k != "sort"}))
    runs = list(order.order(select(project, f))[: PAGE + 1])
    return render(
        request,
        "runs/list.html",
        {
            "project": project,
            "runs": runs[:PAGE],
            "may_run": can(request.user, project, "run"),
            "more": len(runs) > PAGE,
            "page_size": PAGE,
            "f": f,
            "sorting": order.shown(runs),
            "statuses": [(k, v, query({**f, "status": k})) for k, v in STATUS_LABELS.items()],
            "periods": [(k, v, query({**f, "zeitraum": k})) for k, v in PERIOD_LABELS.items()],
            "modes": Run.Mode.choices,
            "searching": any(k in f for k in (*TEXTS, "mode")),
            "current": current,
            # Gibt es im Projekt noch gar keinen Job, hilft der Weg zum ersten mehr als «kein Treffer»
            "first": "" if runs or project.runs.exists() else reverse("playbooks:list", args=[slug]),
            "saved": saved,
            "may_save": bool(current) and not any(s["on"] for s in saved),
        },
    )


@login_required
@require_POST
def filter_save(request, slug):
    """Den gezeigten Filter unter einem Namen merken; gleicher Name ersetzt den alten"""
    project = get_project_or_404(request.user, slug, "view")
    value = query(read(QueryDict(request.POST.get("query", "")[:2000])))
    name = request.POST.get("name", "").strip()[:60]
    mine = SavedFilter.objects.filter(user=request.user, project=project)
    if not name or not value:
        messages.error(request, _("Bitte einen Namen eingeben"))
    elif not mine.filter(name=name).exists() and mine.count() >= MAX_SAVED:
        messages.error(request, _("Höchstens %(n)s gespeicherte Filter pro Projekt") % {"n": MAX_SAVED})
    else:
        SavedFilter.objects.update_or_create(user=request.user, project=project, name=name, defaults={"query": value})
    return redirect(reverse("runs:list", args=[slug]) + (f"?{value}" if value else ""))


@login_required
@require_POST
def filter_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "view")
    get_object_or_404(SavedFilter, pk=pk, user=request.user, project=project).delete()
    return redirect("runs:list", slug=slug)
