import re

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from projects.models import Project
from repos.models import Repository

_REL = re.compile(r"^(?!-)[A-Za-z0-9._/-]{1,300}$")


def validate_repo_path(path: str) -> None:
    if not path or path.startswith("/") or not _REL.match(path) or ".." in path.split("/"):
        raise ValidationError(_("Please enter a relative path in the repository, without “..”"))


class Inventory(models.Model):
    class Kind(models.TextChoices):
        STATIC = "static", _("Static (maintained here)")
        REPO = "repo", _("File in the repository")
        PLUGIN = "plugin", _("Dynamic (Proxmox VE, Azure)")
        COMBINED = "combined", _("Combined (several inventories)")

    class Source(models.TextChoices):
        PROXMOX = "proxmox", _("Proxmox VE")
        AZURE = "azure", _("Azure")

    class Format(models.TextChoices):
        INI = "ini", _("INI")
        YAML = "yaml", _("YAML")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="inventories")
    name = models.CharField(_("Name"), max_length=100)
    kind = models.CharField(_("Type"), max_length=10, choices=Kind.choices, default=Kind.STATIC)
    fmt = models.CharField(_("Format"), max_length=10, choices=Format.choices, default=Format.INI)
    content = models.TextField(_("Content"), blank=True)
    repository = models.ForeignKey(
        Repository, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("Repository")
    )
    path = models.CharField(_("Path in the repository"), max_length=300, blank=True)
    # Dynamic: the plugin configuration is in content, the credentials are in the credential
    source = models.CharField(_("Source"), max_length=10, choices=Source.choices, blank=True)
    credential = models.ForeignKey(
        "credentials.Credential",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("Credential for the source"),
    )
    # Combined: hosts from several static or dynamic inventories, optionally filtered
    sources = models.ManyToManyField(
        "self", symmetrical=False, blank=True, related_name="used_in", verbose_name=_("Sources")
    )
    pattern = models.CharField(
        _("Filter"),
        max_length=500,
        blank=True,
        help_text=_("Ansible pattern, e.g. “webserver:&prod” or “all:!test”. Empty: all hosts of the sources"),
    )
    ssh_known_hosts = models.TextField(_("SSH host keys (known_hosts)"), blank=True)
    description = models.TextField(_("Description"), blank=True, max_length=500)
    host_count = models.PositiveIntegerField(default=0, editable=False)
    # Hosts read last, empty = only known by the job (inventories/known.py)
    host_names = models.JSONField(null=True, default=None, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_inventory_name")]

    def __str__(self) -> str:
        return self.name

    @property
    def icon(self) -> str:
        return {"repo": "git", "plugin": "server", "combined": "list"}.get(self.kind, "doc")
