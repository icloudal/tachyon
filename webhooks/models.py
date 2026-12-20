"""Eingehende Webhooks von GitLab und Azure DevOps. Das Secret wird nur als SHA-256 gespeichert und einmal angezeigt"""

import hashlib
import hmac
import secrets
import uuid

from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from playbooks.models import Template
from projects.models import Project
from runs.models import Run


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class Webhook(models.Model):
    class Kind(models.TextChoices):
        GITLAB = "gitlab", "GitLab"
        AZURE = "azure_devops", "Azure DevOps"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="webhooks")
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(_("Name"), max_length=100)
    kind = models.CharField(_("Quelle"), max_length=20, choices=Kind.choices, default=Kind.GITLAB)
    template = models.ForeignKey(Template, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    workflow = models.ForeignKey(
        "workflows.Workflow", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    mode = models.CharField(_("Modus"), max_length=10, choices=Run.Mode.choices, default=Run.Mode.RUN)
    branch = models.CharField(_("Branch"), max_length=200, blank=True, help_text=_("Leer = jeder Branch"))
    on_push = models.BooleanField(_("Bei Push"), default=True)
    on_merge = models.BooleanField(_("Bei Merge eines Merge/Pull Requests"), default=False)
    enabled = models.BooleanField(_("Aktiv"), default=True)
    secret_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def new_secret(self) -> str:
        raw = secrets.token_urlsafe(32)
        self.secret_hash = _hash(raw)
        return raw

    def check_secret(self, raw: str) -> bool:
        return bool(raw) and hmac.compare_digest(_hash(raw), self.secret_hash)

    def url_path(self) -> str:
        return reverse("webhooks:receive", args=[self.uid])

    def target_name(self) -> str:
        if self.workflow_id:
            return f"Workflow: {self.workflow.name}"
        return self.template.name if self.template_id else "–"


class Delivery(models.Model):
    """Eingegangene Aufrufe (die letzten pro Webhook), zur Fehlersuche"""

    class Result(models.TextChoices):
        STARTED = "started", _("Gestartet")
        IGNORED = "ignored", _("Ignoriert")
        DENIED = "denied", _("Abgelehnt")
        INVALID = "invalid", _("Ungültig")
        FAILED = "failed", _("Fehler beim Start")

    webhook = models.ForeignKey(Webhook, on_delete=models.CASCADE, related_name="deliveries")
    received_at = models.DateTimeField(auto_now_add=True)
    event = models.CharField(max_length=60, blank=True)
    ref = models.CharField(max_length=200, blank=True)
    sender = models.CharField(max_length=200, blank=True)
    result = models.CharField(max_length=10, choices=Result.choices)
    detail = models.CharField(max_length=300, blank=True)
    run = models.ForeignKey(Run, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    workflow_run = models.ForeignKey(
        "workflows.WorkflowRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at", "-id"]

    def __str__(self) -> str:
        return f"{self.webhook} {self.received_at:%Y-%m-%d %H:%M} {self.result}"
