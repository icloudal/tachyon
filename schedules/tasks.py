"""Fällige Zeitpläne starten. Celery Beat ruft «schedules.tick» jede Minute auf"""

import logging

from celery import shared_task
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from audit.record import record
from runs import service
from schedules.models import Schedule

log = logging.getLogger(__name__)


def tick() -> int:
    """Startet alle fälligen Zeitpläne und gibt die Zahl der gestarteten Jobs zurück

    Ein Zeitplan startet nicht erneut, solange sein letzter Job noch wartet oder läuft.
    Verpasste Termine (z. B. Worker aus) werden nicht nachgeholt: es gibt höchstens einen Start
    """
    now = timezone.now()
    started = 0
    due = Schedule.objects.filter(enabled=True, next_run_at__lte=now).values_list("pk", flat=True)
    for pk in list(due):
        with transaction.atomic():
            s = (
                Schedule.objects.select_for_update(skip_locked=True, of=("self",))
                .select_related("template__project", "template__inventory", "template__environment", "last_run")
                .filter(pk=pk, enabled=True, next_run_at__lte=now)
                .first()
            )
            if s is None:
                continue
            busy = s.last_run is not None and not s.last_run.is_final
            if busy:
                # Nächster Versuch beim nächsten Termin, nicht in jeder Minute erneut
                s.next_run_at = s.compute_next(now)
                s.save(update_fields=["next_run_at"])
                continue
            try:
                run = service.start_run(
                    s.template, s.mode, None, audit={"via": "schedule", "schedule": s.pk, "cron": s.cron}, schedule=s
                )
            except ValidationError as exc:
                record(
                    "schedule.skipped",
                    project=s.project,
                    target=str(s.pk),
                    data={"template": s.template.name, "reason": "; ".join(exc.messages)[:300]},
                )
                log.warning("Zeitplan %s übersprungen: %s", s.pk, exc.messages)
                run = None
            if run is not None:
                s.last_run = run
                started += 1
            s.next_run_at = s.compute_next(now)
            s.save(update_fields=["next_run_at", "last_run"])
    return started


@shared_task(name="schedules.tick", ignore_result=True)
def tick_task() -> int:
    return tick()
