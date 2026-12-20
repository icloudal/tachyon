from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from playbooks.models import Template
from projects.models import Project
from schedules.cron import Cron, CronError


def validate_cron(value: str) -> None:
    try:
        Cron.parse(value)
    except CronError as exc:
        raise ValidationError(_("Ungültiger Cron-Ausdruck: %(err)s"), params={"err": str(exc)}) from exc


class Schedule(models.Model):
    """Startet ein Job-Template regelmässig, z. B. nachts im Check-Mode für die Drift-Erkennung"""

    MODES = [("check", _("Check-Mode (Drift-Erkennung)")), ("run", _("Apply"))]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="schedules")
    template = models.ForeignKey(
        Template, on_delete=models.CASCADE, related_name="schedules", verbose_name=_("Job-Template")
    )
    cron = models.CharField(
        _("Cron-Ausdruck"),
        max_length=100,
        validators=[validate_cron],
        help_text=_("Minute Stunde Tag Monat Wochentag, z. B. «0 3 * * 1-5» = Mo–Fr um 03:00"),
    )
    mode = models.CharField(_("Modus"), max_length=10, choices=MODES, default="check")
    enabled = models.BooleanField(_("Aktiv"), default=True, help_text=_("Inaktive Zeitpläne starten keine Jobs"))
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

    def compute_next(self, after=None):
        return Cron.parse(self.cron).next_after(after or timezone.now())
