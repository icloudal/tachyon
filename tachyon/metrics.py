"""Metrics for Prometheus at /metrics (text format 0.0.4)

Calculated from the database, therefore the same in all web copies. Switched off without TACHYON_METRICS_TOKEN
(404); otherwise only with "Authorization: Bearer <token>" """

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
    out += _lines("tachyon_jobs_running", "gauge", "Running jobs", [({}, runs.filter(status="running").count())])
    out += _lines("tachyon_jobs_queued", "gauge", "Queued jobs", [({}, runs.filter(status="queued").count())])
    finished = (
        runs.filter(status__in=FINAL)
        .values("project__slug", "status")
        .annotate(n=Count("id"))
        .order_by("project__slug")
    )
    out += _lines(
        "tachyon_jobs_finished_total",
        "counter",
        "Finished jobs by project and status",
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
    out += _lines("tachyon_job_duration_seconds_sum", "counter", "Total runtime of finished jobs", sums)
    out += _lines("tachyon_job_duration_seconds_count", "counter", "Number of finished jobs with a runtime", counts)
    from backups.models import BackupStatus, BackupTarget

    status = BackupStatus.objects.filter(pk=1).first() or BackupStatus()
    stamp = status.last_ok_at.timestamp() if status.last_ok_at else 0
    out += _lines("tachyon_backup_last_success_seconds", "gauge", "Time of the last backup", [({}, int(stamp))])
    out += _lines(
        "tachyon_backup_ok", "gauge", "0 if the last automatic backup failed", [({}, int(not status.last_error))]
    )
    targets = list(BackupTarget.objects.filter(enabled=True))
    out += _lines(
        "tachyon_backup_copy_last_success_seconds",
        "gauge",
        "Time of the last copy to a backup target",
        [({"target": t.name}, int(t.last_ok_at.timestamp()) if t.last_ok_at else 0) for t in targets],
    )
    out += _lines(
        "tachyon_backup_copy_ok",
        "gauge",
        "0 if the last copy to a backup target failed",
        [({"target": t.name}, int(not t.last_error)) for t in targets],
    )
    waiting = StepRun.objects.filter(status=StepRun.Status.WAITING).count()
    out += _lines("tachyon_approvals_waiting", "gauge", "Workflow steps waiting for approval", [({}, waiting)])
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
