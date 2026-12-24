"""Workflows: Job-Templates und Freigaben als lineare Kette, Schritt für Schritt"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from playbooks.models import Template
from projects.models import Project
from runs.models import Run


class Workflow(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="workflows")
    name = models.CharField(_("Name"), max_length=100)
    description = models.TextField(_("Beschreibung"), blank=True, max_length=500)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_workflow_name")]

    def __str__(self) -> str:
        return self.name


class Step(models.Model):
    class Kind(models.TextChoices):
        TEMPLATE = "template", _("Job-Template")
        APPROVAL = "approval", _("Freigabe")

    class OnFailure(models.TextChoices):
        STOP = "stop", _("Workflow stoppen")
        CONTINUE = "continue", _("Weiter mit dem nächsten Schritt")

    class RunWhen(models.TextChoices):
        SUCCESS = "success", _("Wenn bisher alles erfolgreich war")
        FAILURE = "failure", _("Nur nach einem Fehler (z. B. Rollback)")
        ALWAYS = "always", _("Immer (z. B. Aufräumen, Meldung)")

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="steps")
    position = models.PositiveIntegerField()
    kind = models.CharField(_("Art"), max_length=10, choices=Kind.choices)
    template = models.ForeignKey(
        Template, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Job-Template")
    )
    mode = models.CharField(_("Modus"), max_length=10, choices=Run.Mode.choices, default=Run.Mode.RUN)
    on_failure = models.CharField(_("Bei Fehler"), max_length=10, choices=OnFailure.choices, default=OnFailure.STOP)
    run_when = models.CharField(_("Ausführen"), max_length=10, choices=RunWhen.choices, default=RunWhen.SUCCESS)
    # Freigabe: Frage an die freigebende Person und Frist in Stunden (0 = ohne Frist)
    prompt = models.CharField(_("Frage"), max_length=300, blank=True)
    timeout_hours = models.PositiveIntegerField(_("Frist in Stunden"), default=24)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.position}. {self.label()}"

    def label(self) -> str:
        if self.kind == self.Kind.APPROVAL:
            return self.prompt or str(_("Freigabe"))
        return self.template.name if self.template else "–"

    def facts(self) -> list[str]:
        """Kurze Angaben unter dem Namen"""
        if self.kind == self.Kind.APPROVAL:
            hours = self.timeout_hours
            limit = ngettext("Frist %(n)s Stunde", "Frist %(n)s Stunden", hours) % {"n": hours}
            return [_("Zweite Person"), limit if hours else _("ohne Frist")]
        return [_("Bei Fehler: stoppen") if self.on_failure == self.OnFailure.STOP else _("Bei Fehler: weiter")]


class WorkflowRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", _("Läuft")
        WAITING = "waiting", _("Wartet auf Freigabe")
        SUCCESS = "success", _("Erfolgreich")
        FAILED = "failed", _("Fehlgeschlagen")
        DENIED = "denied", _("Abgelehnt")
        CANCELED = "canceled", _("Abgebrochen")

    FINAL = {Status.SUCCESS, Status.FAILED, Status.DENIED, Status.CANCELED}

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="workflow_runs")
    workflow = models.ForeignKey(Workflow, null=True, on_delete=models.SET_NULL, related_name="runs")
    workflow_name = models.CharField(max_length=100)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"Workflow #{self.pk} {self.workflow_name}"

    @property
    def is_final(self) -> bool:
        return self.status in self.FINAL


class StepRun(models.Model):
    """Ein Schritt eines gestarteten Workflows. Die Einstellungen werden beim Start kopiert, damit spätere
    Änderungen am Workflow laufende Workflows nicht verändern"""

    class Status(models.TextChoices):
        PENDING = "pending", _("Ausstehend")
        RUNNING = "running", _("Läuft")
        WAITING = "waiting", _("Wartet auf Freigabe")
        SUCCESS = "success", _("Erfolgreich")
        FAILED = "failed", _("Fehlgeschlagen")
        APPROVED = "approved", _("Freigegeben")
        DENIED = "denied", _("Abgelehnt")
        EXPIRED = "expired", _("Frist abgelaufen")
        SKIPPED = "skipped", _("Übersprungen")
        CANCELED = "canceled", _("Abgebrochen")

    wrun = models.ForeignKey(WorkflowRun, on_delete=models.CASCADE, related_name="steps")
    position = models.PositiveIntegerField()
    kind = models.CharField(max_length=10, choices=Step.Kind.choices)
    name = models.CharField(max_length=300)
    template = models.ForeignKey(Template, null=True, on_delete=models.SET_NULL, related_name="+")
    mode = models.CharField(max_length=10, choices=Run.Mode.choices, default=Run.Mode.RUN)
    on_failure = models.CharField(max_length=10, choices=Step.OnFailure.choices, default=Step.OnFailure.STOP)
    run_when = models.CharField(max_length=10, choices=Step.RunWhen.choices, default=Step.RunWhen.SUCCESS)
    timeout_hours = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    run = models.OneToOneField(Run, null=True, blank=True, on_delete=models.SET_NULL, related_name="workflow_step")
    error = models.CharField(max_length=500, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    comment = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["wrun", "position"], name="unique_step_position")]

    def __str__(self) -> str:
        return f"{self.position}. {self.name}"

    @property
    def deadline(self):
        from datetime import timedelta

        if self.kind != Step.Kind.APPROVAL or not self.timeout_hours or not self.started_at:
            return None
        return self.started_at + timedelta(hours=self.timeout_hours)
