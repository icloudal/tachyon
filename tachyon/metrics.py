"""Kennzahlen für Prometheus unter /metrics (Text-Format 0.0.4)

Aus der Datenbank berechnet, daher in allen Web-Kopien gleich. Ohne TACHYON_METRICS_TOKEN ausgeschaltet (404);
sonst nur mit «Authorization: Bearer <Token>»
"""

import hmac

from django.db.models import Count, DurationField, ExpressionWrapper, F, Sum
from django.http import Http404, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from tachyon import branding

FINAL = ("success", "failed", "error", "canceled")


def label(value) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _lines(name: str, kind: str, help_text: str, samples) -> list[str]:
    out = [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"]
    for labels, value in samples:
        lab = ",".join(f'{k}="{label(v)}"' for k, v in labels.items())
        out.append(f"{name}{{{lab}}} {value}" if lab else f"{name} {value}")
    return out


def _num(value) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def collect() -> str:
    from runs.models import Run
    from workflows.models import StepRun

    runs = Run.objects
    out = []
    out += _lines("tachyon_info", "gauge", "Version", [({"version": branding.APP_VERSION}, 1)])
    out += _lines("tachyon_jobs_running", "gauge", "Laufende Jobs", [({}, runs.filter(status="running").count())])
    out += _lines("tachyon_jobs_queued", "gauge", "Wartende Jobs", [({}, runs.filter(status="queued").count())])
    finished = (
        runs.filter(status__in=FINAL)
        .values("project__slug", "status")
        .annotate(n=Count("id"))
        .order_by("project__slug")
    )
    out += _lines(
        "tachyon_jobs_finished_total",
        "counter",
        "Beendete Jobs nach Projekt und Status",
        [({"project": r["project__slug"], "status": r["status"]}, r["n"]) for r in finished],
    )
    took = ExpressionWrapper(F("finished_at") - F("started_at"), output_field=DurationField())
    durations = (
        runs.filter(status__in=FINAL, started_at__isnull=False, finished_at__isnull=False)
        .values("project__slug")
        .annotate(total=Sum(took), n=Count("id"))
        .order_by("project__slug")
    )
    sums, counts = [], []
    for r in durations:
        labels = {"project": r["project__slug"]}
        sums.append((labels, _num(round(r["total"].total_seconds(), 3)) if r["total"] else 0))
        counts.append((labels, r["n"]))
    out += _lines("tachyon_job_duration_seconds_sum", "counter", "Summe der Laufzeiten beendeter Jobs", sums)
    out += _lines("tachyon_job_duration_seconds_count", "counter", "Anzahl beendeter Jobs mit Laufzeit", counts)
    waiting = StepRun.objects.filter(status=StepRun.Status.WAITING).count()
    out += _lines("tachyon_approvals_waiting", "gauge", "Workflow-Schritte, die auf Freigabe warten", [({}, waiting)])
    return "\n".join(out) + "\n"


@require_GET
@never_cache
def metrics(request):
    from systemconfig import runtime

    token = runtime.get().metrics_token
    if not token:
        raise Http404
    given = request.headers.get("Authorization", "")
    if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
        response = HttpResponse("Unauthorized\n", status=401, content_type="text/plain")
        response["WWW-Authenticate"] = 'Bearer realm="tachyon-metrics"'
        return response
    return HttpResponse(collect(), content_type="text/plain; version=0.0.4; charset=utf-8")
