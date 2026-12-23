import json

from django.contrib.auth.decorators import login_required
from django.db.models import Case, CharField, Count, F, Value, When
from django.http import Http404
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET

from inventories import known
from projects.permissions import get_project_or_404
from ui import sorting

from . import patches
from .models import HostFacts, HostResult

STATES = {"alle": _("Alle"), "failed": "failed", "unreachable": "unreachable", "changed": "changed", "ok": "ok"}
MAX_HOSTS = 1000
MAX_HISTORY = 100


_ORDER = {"unreachable": 0, "failed": 1, "changed": 2, "ok": 3}
HOST_COLUMNS = {
    "host": (lambda h: sorting.natural_key(h["host"]), False),
    "ergebnis": (lambda h: _ORDER[h["state"]], False),
    "job": (lambda h: h["run"], True),
    "beendet": (lambda h: h["finished_at"], True),
    "jobs": (lambda h: h["runs"], True),
}
_started_by = Case(
    When(run__created_by__isnull=False, then=F("run__created_by__username")),
    When(run__schedule__isnull=False, then=Value(_("Zeitplan"), output_field=CharField())),
    output_field=CharField(),
)
RESULT_COLUMNS = {
    "job": ("run_id", True),
    "beendet": ("finished_at", True),
    "template": (sorting.natural("run__template_name"), False),
    "von": (sorting.natural(_started_by), False),
    "modus": ("run__mode", False),
    "ergebnis": (sorting.status("state"), False),
    **{k: (k, True) for k in ("ok", "changed", "failed", "skipped")},
}


def latest_per_host(project, state: str = "", query: str = "", order: sorting.Sorting | None = None) -> list[dict]:
    """Letztes Ergebnis jedes Hosts (PostgreSQL DISTINCT ON), dazu Anzahl Jobs und letzter Zeitpunkt"""
    qs = HostResult.objects.filter(project=project)
    if query:
        qs = qs.filter(host__icontains=query)
    latest = list(
        qs.order_by("host", "-finished_at", "-run_id")
        .distinct("host")
        .select_related("run")
        .only("host", "state", "run_id", "run__template_name", "finished_at", "ok", "changed", "failed", "unreachable")
    )
    totals = {r["host"]: r for r in qs.values("host").annotate(runs=Count("id"))}
    out = []
    for r in latest:
        if state and r.state != state:
            continue
        out.append(
            {
                "host": r.host,
                "state": r.state,
                "run": r.run_id,
                "template": r.run.template_name,
                "finished_at": r.finished_at,
                "runs": totals[r.host]["runs"],
                "result": r,
            }
        )
    out.sort(key=lambda h: (_ORDER[h["state"]], h["host"]))
    return (order.order_rows(out) if order else out)[:MAX_HOSTS]


@login_required
@require_GET
def host_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    state = request.GET.get("zustand", "alle")
    if state not in STATES:
        state = "alle"
    query = request.GET.get("q", "").strip()[:255]
    order = sorting.Sorting(HOST_COLUMNS, request.GET)
    hosts = latest_per_host(project, "" if state == "alle" else state, query, order)
    current = known.hosts([project]).get(project.pk, set())
    seen = set(HostResult.objects.filter(project=project).order_by().values_list("host", flat=True).distinct())
    # Nur wenn alle Inventories bekannt sind, lässt sich sagen, dass ein Host in keinem mehr steht
    sure = not project.inventories.filter(host_names__isnull=True).exists()
    for h in hosts:
        h["gone"] = sure and h["host"] not in current
    return render(
        request,
        "hosts/list.html",
        {
            "project": project,
            "hosts": hosts,
            "state": state,
            "states": STATES,
            "q": query,
            "sorting": order.shown(hosts),
            "current": len(current),
            "waiting": sorted(current - seen, key=sorting.natural_key),
        },
    )


@login_required
@require_GET
def host_detail(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    name = request.GET.get("name", "")
    order = sorting.Sorting(RESULT_COLUMNS, request.GET)
    history = HostResult.objects.filter(project=project, host=name).select_related("run", "run__created_by")
    results = list(order.order(history)[:MAX_HISTORY])
    facts = HostFacts.objects.filter(project=project, host=name).select_related("run").first() if name else None
    if not name or not (results or facts):
        raise Http404
    pretty = json.dumps(facts.facts, indent=2, sort_keys=True, ensure_ascii=False, default=str) if facts else ""
    return render(
        request,
        "hosts/detail.html",
        {
            "project": project,
            "name": name,
            "results": results,
            "sorting": order.shown(results),
            "partial": bool(order.value) and len(results) == MAX_HISTORY,
            "facts": facts,
            "facts_json": pretty,
            "patch": patches.of_host(project, name),
        },
    )


@login_required
@require_GET
def patch_list(request, slug):
    """Update-Stand aller Hosts, auf denen schon ein Job lief"""
    project = get_project_or_404(request.user, slug, "view")
    order = sorting.Sorting(patches.COLUMNS, request.GET)
    query = request.GET.get("q", "").strip()[:255]
    rows = patches.rows(project)
    state = request.GET.get("stand", "")
    shown = [r for r in rows if r.matches(state) and query.lower() in r.host.lower()]
    shown = (order.order_rows(shown) if order.value else shown)[:MAX_HOSTS]
    return render(
        request,
        "hosts/patches.html",
        {
            "project": project,
            "rows": shown,
            "tiles": patches.tiles(rows),
            "total": len(rows),
            "state": state if state in patches.STATES else "",
            "q": query,
            "days": patches.DAYS,
            "sorting": order.shown(shown),
        },
    )
