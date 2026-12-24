from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Role(models.TextChoices):
    OWNER = "owner", _("Owner")
    MANAGER = "manager", _("Maintainer")
    RUNNER = "runner", _("Operator")
    GUEST = "guest", _("Viewer")


class RunnerProfile(models.Model):
    """Where the job pods of projects run (nodeSelector, tolerations, limits); maintained by admins"""

    name = models.CharField(_("Name"), max_length=100, unique=True)
    slug = models.SlugField(_("Short name"), max_length=40, unique=True, help_text=_("Set as a pod label"))
    description = models.TextField(_("Description"), blank=True, max_length=500)
    node_selector_yaml = models.TextField(_("nodeSelector (YAML)"), blank=True)
    tolerations_yaml = models.TextField(_("Tolerations (YAML)"), blank=True)
    cpu_limit = models.CharField(_("CPU per job pod"), max_length=10, blank=True)
    memory_limit = models.CharField(_("Memory per job pod"), max_length=10, blank=True)
    node_selector = models.JSONField(default=dict, editable=False)
    tolerations = models.JSONField(default=list, editable=False)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Project(models.Model):
    name = models.CharField(_("Name"), max_length=100)
    slug = models.SlugField(_("Short name"), max_length=60, unique=True)
    description = models.TextField(_("Description"), blank=True)
    # Empty: initials. Otherwise an icon from projects/icons.py or "img-…" for an own picture
    icon = models.CharField(_("Symbol"), max_length=20, blank=True)
    runner_profile = models.ForeignKey(
        RunnerProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name="projects"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ProjectAlias(models.Model):
    """Previous short name of a project: old addresses, API calls and bookmarks keep working"""

    slug = models.SlugField(max_length=60, unique=True)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="aliases")

    def __str__(self) -> str:
        return f"{self.slug} → {self.project.slug}"


class ProjectImage(models.Model):
    """Own picture of a project. Separate table, so that it is not loaded with every project"""

    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="image")
    png = models.BinaryField()

    def __str__(self) -> str:
        return f"{self.project}"


class Membership(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(_("Role"), max_length=20, choices=Role.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "user"], name="unique_membership")]

    def __str__(self) -> str:
        return f"{self.user} @ {self.project}: {self.role}"
