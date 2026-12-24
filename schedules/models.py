from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from playbooks.models import Template
from projects.models import Project
from schedules.cron import Cron, CronError, describe


def validate_cron(value: str) -> None:
    try:
        Cron.parse(value)
    except CronError as exc:
        raise ValidationError(_("Invalid cron expression: %(err)s"), params={"err": str(exc)}) from exc


class Schedule(models.Model):
    """Starts a job template regularly, e.g. at night in check mode for drift detection"""

    MODES = [("check", _("Check mode (drift detection)")), ("run", _("Apply"))]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="schedules")
    template = models.ForeignKey(
        Template, on_delete=models.CASCADE, related_name="schedules", verbose_name=_("Job template")
    )
    cron = models.CharField(
        _("Cron expression"),
        max_length=100,
        validators=[validate_cron],
        help_text=_("Minute hour day month weekday, e.g. “0 3 * * 1-5” = Mon–Fri at 03:00"),
    )
    mode = models.CharField(_("Mode"), max_length=10, choices=MODES, default="check")
    enabled = models.BooleanField(_("Active"), default=True, help_text=_("Inactive schedules do not start jobs"))
    next_run_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_run = models.ForeignKey("runs.Run", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["template__name", "pk"]

    def __str__(self) -> str:
        return f"{self.template} ({self.cron})"

    def save(self, *args, **kwargs):
        if self.next_run_at is None:
            self.next_run_at = self.compute_next()
        super().save(*args, **kwargs)

    @property
    def words(self) -> str:
        return describe(self.cron)

    def compute_next(self, after=None):
        return Cron.parse(self.cron).next_after(after or timezone.now())


class Window(models.Model):
    """Time window for Apply: blocked period (no Apply inside) or maintenance window (Apply only inside)"""

    class Kind(models.TextChoices):
        BLOCK = "block", _("Blocked period: no Apply during this time")
        MAINTENANCE = "maintenance", _("Maintenance window: Apply only during this time")

    class Repeat(models.TextChoices):
        WEEKLY = "weekly", _("Every week")
        ONCE = "once", _("Once")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="windows")
    name = models.CharField(_("Name"), max_length=100)
    kind = models.CharField(_("Type"), max_length=12, choices=Kind.choices, default=Kind.BLOCK)
    inventories = models.ManyToManyField(
        "inventories.Inventory",
        blank=True,
        related_name="+",
        verbose_name=_("Inventories"),
        help_text=_("Without a selection it applies to all inventories of the project"),
    )
    repeat = models.CharField(_("Repeat"), max_length=8, choices=Repeat.choices, default=Repeat.WEEKLY)
    weekdays = models.JSONField(_("Weekdays"), default=list, blank=True)  # 0 = Monday
    start_time = models.TimeField(_("Start time"), null=True, blank=True)
    end_time = models.TimeField(
        _("End time"),
        null=True,
        blank=True,
        help_text=_("Earlier than or equal to the start time: ends on the next day"),
    )
    starts_at = models.DateTimeField(_("Starts at"), null=True, blank=True)
    ends_at = models.DateTimeField(_("End"), null=True, blank=True)
    enabled = models.BooleanField(_("Active"), default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self) -> str:
        return self.name

    def periods(self, now):
        """(start, end) from yesterday until in eight days, exactly one for one-time windows"""
        if self.repeat == self.Repeat.ONCE:
            return [(self.starts_at, self.ends_at)] if self.starts_at and self.ends_at else []
        if self.start_time is None or self.end_time is None:
            return []
        today = timezone.localtime(now).date()
        out = []
        for offset in range(-1, 9):
            day = today + timedelta(days=offset)
            if day.weekday() in self.weekdays:
                last = day if self.end_time > self.start_time else day + timedelta(days=1)
                out.append(
                    (
                        timezone.make_aware(datetime.combine(day, self.start_time)),
                        timezone.make_aware(datetime.combine(last, self.end_time)),
                    )
                )
        return out

    def active_until(self, now):
        ends = [end for start, end in self.periods(now) if start <= now < end]
        return max(ends) if ends else None

    def next_start(self, now):
        starts = [start for start, _end in self.periods(now) if start > now]
        return min(starts) if starts else None

    def days_label(self) -> str:
        from django.utils.dates import WEEKDAYS_ABBR

        days = sorted(self.weekdays)
        if len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
            return f"{WEEKDAYS_ABBR[days[0]]}–{WEEKDAYS_ABBR[days[-1]]}"
        return ", ".join(str(WEEKDAYS_ABBR[d]) for d in days)
