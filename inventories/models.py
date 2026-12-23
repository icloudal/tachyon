import re

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from projects.models import Project
from repos.models import Repository

_REL = re.compile(r"^(?!-)[A-Za-z0-9._/-]{1,300}$")


def validate_repo_path(path: str) -> None:
    if not path or path.startswith("/") or not _REL.match(path) or ".." in path.split("/"):
        raise ValidationError(_("Bitte einen relativen Pfad im Repository angeben, ohne «..»"))


class Inventory(models.Model):
    class Kind(models.TextChoices):
        STATIC = "static", _("Statisch (hier gepflegt)")
        REPO = "repo", _("Datei im Repository")
        PLUGIN = "plugin", _("Dynamisch (Proxmox VE, Azure)")
        COMBINED = "combined", _("Kombiniert (mehrere Inventories)")

    class Source(models.TextChoices):
        PROXMOX = "proxmox", _("Proxmox VE")
        AZURE = "azure", _("Azure")

    class Format(models.TextChoices):
        INI = "ini", _("INI")
        YAML = "yaml", _("YAML")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="inventories")
    name = models.CharField(_("Name"), max_length=100)
    kind = models.CharField(_("Art"), max_length=10, choices=Kind.choices, default=Kind.STATIC)
    fmt = models.CharField(_("Format"), max_length=10, choices=Format.choices, default=Format.INI)
    content = models.TextField(_("Inhalt"), blank=True)
    repository = models.ForeignKey(
        Repository, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("Repository")
    )
    path = models.CharField(_("Pfad im Repository"), max_length=300, blank=True)
    # Dynamisch: Plugin-Konfiguration steht in content, Zugangsdaten im Credential
    source = models.CharField(_("Quelle"), max_length=10, choices=Source.choices, blank=True)
    credential = models.ForeignKey(
        "credentials.Credential",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("Credential für die Quelle"),
    )
    # Kombiniert: Hosts aus mehreren statischen oder dynamischen Inventories, optional gefiltert
    sources = models.ManyToManyField(
        "self", symmetrical=False, blank=True, related_name="used_in", verbose_name=_("Quellen")
    )
    pattern = models.CharField(
        _("Filter"),
        max_length=500,
        blank=True,
        help_text=_("Ansible-Muster, z. B. «webserver:&prod» oder «all:!test». Leer: alle Hosts der Quellen"),
    )
    ssh_known_hosts = models.TextField(_("SSH-Host-Keys (known_hosts)"), blank=True)
    description = models.TextField(_("Beschreibung"), blank=True, max_length=500)
    host_count = models.PositiveIntegerField(default=0, editable=False)
    # Zuletzt gelesene Hosts, leer = erst beim Job bekannt (inventories/known.py)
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
