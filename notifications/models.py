import ipaddress
import re
import uuid
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import models
from django.utils.translation import gettext_lazy as _

from credentials import crypto
from projects.models import Project
from systemconfig import runtime

MAX_RECIPIENTS = 20


def parse_recipients(raw: str) -> list[str]:
    return [a for a in re.split(r"[\s,;]+", raw or "") if a]


def validate_recipients(raw: str) -> None:
    addrs = parse_recipients(raw)
    if not addrs:
        raise ValidationError(_("Enter at least one e-mail address"))
    if len(addrs) > MAX_RECIPIENTS:
        raise ValidationError(_("At most %(n)s recipients"), params={"n": MAX_RECIPIENTS})
    for a in addrs:
        try:
            validate_email(a)
        except ValidationError as exc:
            raise ValidationError(_("Invalid e-mail address: %(a)s"), params={"a": a}) from exc


def validate_webhook_url(url: str) -> None:
    """Only https and only allowed hosts (default: Microsoft Power Automate), no IP addresses"""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        raise ValidationError(_("The webhook URL must start with https://"))
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValidationError(_("IP addresses are not allowed as webhook target"))
    allowed = runtime.get().notify_allowed_hosts
    if allowed and not any(host == a or host.endswith("." + a) for a in allowed):
        raise ValidationError(
            _("Host %(host)s is not allowed. Allowed: %(allowed)s (TACHYON_NOTIFY_ALLOWED_HOSTS)"),
            params={"host": host, "allowed": ", ".join(allowed)},
        )


class Channel(models.Model):
    """Target for messages about jobs of a project: email, Teams, Slack, Mattermost or own webhook (JSON)"""

    class Kind(models.TextChoices):
        EMAIL = "email", _("E-mail")
        TEAMS = "teams", _("Microsoft Teams")
        SLACK = "slack", "Slack"
        MATTERMOST = "mattermost", "Mattermost"
        WEBHOOK = "webhook", _("Own webhook (JSON)")

    uid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="channels")
    name = models.CharField(_("Name"), max_length=100)
    kind = models.CharField(_("Type"), max_length=10, choices=Kind.choices, default=Kind.TEAMS)
    recipients = models.TextField(
        _("Recipients"),
        blank=True,
        max_length=2000,
        help_text=_("E-mail addresses, separated by comma or line break"),
    )
    # Webhook URL, encrypted: it usually contains a secret and is enough to post
    ciphertext = models.BinaryField(editable=False, default=b"")
    key_id = models.CharField(max_length=40, editable=False, blank=True)
    on_failure = models.BooleanField(_("Failed jobs"), default=True)
    on_drift = models.BooleanField(_("Drift detected"), default=True)
    on_success = models.BooleanField(_("Successful jobs"), default=False)
    on_start = models.BooleanField(_("Job started"), default=False)
    on_approval = models.BooleanField(_("Approval needed"), default=False)
    on_alert = models.BooleanField(_("Alert triggered"), default=True)
    on_backup = models.BooleanField(_("Backup failed"), default=False)
    language = models.CharField(
        _("Language"), max_length=10, choices=settings.LANGUAGES, default=settings.LANGUAGE_CODE
    )
    enabled = models.BooleanField(_("Active"), default=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_channel_name")]

    def __str__(self) -> str:
        return self.name

    def _aad(self) -> bytes:
        return f"channel:{self.uid}:{self.project_id}".encode()

    @property
    def uses_url(self) -> bool:
        return self.kind != self.Kind.EMAIL

    @property
    def has_url(self) -> bool:
        return bool(self.key_id)

    def set_url(self, url: str) -> None:
        self.key_id, self.ciphertext = crypto.encrypt(url.strip().encode(), aad=self._aad())

    def reveal_url(self) -> str:
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()

    def wants(self, events: set[str]) -> bool:
        return self.enabled and bool(
            ("failed" in events and self.on_failure)
            or ("drift" in events and self.on_drift)
            or ("success" in events and self.on_success)
            or ("start" in events and self.on_start)
            or ("approval" in events and self.on_approval)
            or ("alert" in events and self.on_alert)
            or ("backup" in events and self.on_backup)
        )
