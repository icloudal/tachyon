import json

from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import Http404
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET

from projects.permissions import get_project_or_404

from .models import HostFacts, HostResult

STATES = {"alle": _("Alle"), "failed": "failed", "unreachable": "unreachable", "changed": "changed", "ok": "ok"}
MAX_HOSTS = 1000
MAX_HISTORY = 100


def latest_per_host(project, state: str = "", query: str = "") -> list[dict]:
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
    return out[:MAX_HOSTS]


_ORDER = {"unreachable": 0, "failed": 1, "changed": 2, "ok": 3}


@login_required
@require_GET
def host_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    state = request.GET.get("zustand", "alle")
    if state not in STATES:
        state = "alle"
    query = request.GET.get("q", "").strip()[:255]
    hosts = latest_per_host(project, "" if state == "alle" else state, query)
    return render(
        request,
        "hosts/list.html",
        {"project": project, "hosts": hosts, "state": state, "states": STATES, "q": query},
    )


@login_required
@require_GET
def host_detail(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    name = request.GET.get("name", "")
    results = list(
        HostResult.objects.filter(project=project, host=name).select_related("run", "run__created_by")[:MAX_HISTORY]
    )
    facts = HostFacts.objects.filter(project=project, host=name).select_related("run").first() if name else None
    if not name or not (results or facts):
        raise Http404
    pretty = json.dumps(facts.facts, indent=2, sort_keys=True, ensure_ascii=False, default=str) if facts else ""
    return render(
        request,
        "hosts/detail.html",
        {"project": project, "name": name, "results": results, "facts": facts, "facts_json": pretty},
    )
