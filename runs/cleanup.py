"""Aufbewahrung: alten Job-Output und alte Jobs löschen (Einstellungen › Jobs, Standard: nie)"""

from datetime import timedelta

from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from audit.record import record
from runs.models import Run, RunLine
from systemconfig import runtime

BATCH = 200


def _older_than(days: int, now):
    return (
        Run.objects.filter(status__in=Run.FINAL)
        .annotate(ended=Coalesce("finished_at", "created_at"))
        .filter(ended__lt=now - timedelta(days=days))
        .order_by("pk")
    )


def _latest_per_template() -> list[int]:
    """Letzter abgeschlossener Job je Template und Modus: Drift und «Zuerst beheben» brauchen ihn"""
    return list(
        Run.objects.filter(status__in=Run.FINAL, template__isnull=False)
        .order_by("template_id", "mode", "-created_at", "-id")
        .distinct("template_id", "mode")
        .values_list("pk", flat=True)
    )


def cleanup(now=None) -> dict:
    now = now or timezone.now()
    rt = runtime.get()
    outputs = jobs = 0
    if rt.job_keep_days:
        # Jobs eines noch laufenden Workflows (z. B. wartende Freigabe) bleiben
        old = (
            _older_than(rt.job_keep_days, now)
            .exclude(pk__in=_latest_per_template())
            .exclude(
                pk__in=Run.objects.filter(
                    workflow_step__isnull=False, workflow_step__wrun__finished_at__isnull=True
                ).values("pk")
            )
        )
        while pks := list(old.values_list("pk", flat=True)[:BATCH]):
            RunLine.objects.filter(run_id__in=pks).delete()
            Run.objects.filter(pk__in=pks).delete()
            jobs += len(pks)
    if rt.output_keep_days:
        old = _older_than(rt.output_keep_days, now).filter(Q(line_count__gt=0) | ~Q(timeline=[]), output_deleted=False)
        while pks := list(old.values_list("pk", flat=True)[:BATCH]):
            RunLine.objects.filter(run_id__in=pks).delete()
            Run.objects.filter(pk__in=pks).update(line_count=0, timeline=[], output_deleted=True)
            outputs += len(pks)
    if outputs or jobs:
        record("run.cleanup", data={"outputs": outputs, "jobs": jobs})
    return {"outputs": outputs, "jobs": jobs}
