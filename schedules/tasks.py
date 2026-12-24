"""Start due schedules. Celery Beat calls "schedules.tick" every minute"""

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
    """Starts all due schedules and returns the number of jobs started

    A schedule does not start again as long as its last job is still waiting or running. Missed dates (e.g. worker
    switched off) are not made up for: there is at most one start"""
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
                # Next attempt at the next date, not every minute again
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
                log.warning("Schedule %s skipped: %s", s.pk, exc.messages)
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
