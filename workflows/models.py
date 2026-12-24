"""Workflows: job templates and approvals as a linear chain, step by step"""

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
    description = models.TextField(_("Description"), blank=True, max_length=500)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_workflow_name")]

    def __str__(self) -> str:
        return self.name


class Step(models.Model):
    class Kind(models.TextChoices):
        TEMPLATE = "template", _("Job template")
        APPROVAL = "approval", _("Approval")

    class OnFailure(models.TextChoices):
        STOP = "stop", _("Stop the workflow")
        CONTINUE = "continue", _("Continue with the next step")

    class RunWhen(models.TextChoices):
        SUCCESS = "success", _("If everything has succeeded so far")
        FAILURE = "failure", _("Only after a failure (e.g. rollback)")
        ALWAYS = "always", _("Always (e.g. clean-up, notification)")

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="steps")
    position = models.PositiveIntegerField()
    kind = models.CharField(_("Type"), max_length=10, choices=Kind.choices)
    template = models.ForeignKey(
        Template, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Job template")
    )
    mode = models.CharField(_("Mode"), max_length=10, choices=Run.Mode.choices, default=Run.Mode.RUN)
    on_failure = models.CharField(_("On failure"), max_length=10, choices=OnFailure.choices, default=OnFailure.STOP)
    run_when = models.CharField(_("Run"), max_length=10, choices=RunWhen.choices, default=RunWhen.SUCCESS)
    # Approval: question for the approving person and deadline in hours (0 = no deadline)
    prompt = models.CharField(_("Question"), max_length=300, blank=True)
    timeout_hours = models.PositiveIntegerField(_("Deadline in hours"), default=24)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.position}. {self.label()}"

    def label(self) -> str:
        if self.kind == self.Kind.APPROVAL:
            return self.prompt or str(_("Approval"))
        return self.template.name if self.template else "–"

    def facts(self) -> list[str]:
        """Short details below the name"""
        if self.kind == self.Kind.APPROVAL:
            hours = self.timeout_hours
            limit = ngettext("Deadline %(n)s hour", "Deadline %(n)s hours", hours) % {"n": hours}
            return [_("Second person"), limit if hours else _("no deadline")]
        return [_("On failure: stop") if self.on_failure == self.OnFailure.STOP else _("On failure: continue")]


class WorkflowRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", _("Running")
        WAITING = "waiting", _("Waiting for approval")
        SUCCESS = "success", _("Successful")
        FAILED = "failed", _("Failed")
        DENIED = "denied", _("Denied")
        CANCELED = "canceled", _("Canceled")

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
    """A step of a started workflow. The settings are copied at the start, so that later changes to the workflow do not
    affect running workflows"""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        RUNNING = "running", _("Running")
        WAITING = "waiting", _("Waiting for approval")
        SUCCESS = "success", _("Successful")
        FAILED = "failed", _("Failed")
        APPROVED = "approved", _("Approved")
        DENIED = "denied", _("Denied")
        EXPIRED = "expired", _("Deadline expired")
        SKIPPED = "skipped", _("Skipped")
        CANCELED = "canceled", _("Canceled")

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
