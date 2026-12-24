from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential
from projects.models import Project
from repos.validators import validate_branch, validate_git_url


class Repository(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="repositories")
    name = models.CharField(_("Name"), max_length=100)
    url = models.CharField(_("Git address"), max_length=500, validators=[validate_git_url])
    branch = models.CharField(_("Branch"), max_length=200, default="main", validators=[validate_branch])
    credential = models.ForeignKey(
        Credential, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("Credential")
    )
    ssh_known_hosts = models.TextField(_("SSH host key (known_hosts)"), blank=True)
    submodules = models.BooleanField(
        _("Load Git submodules"),
        default=False,
        help_text=_("Only from the same Git server, with the same credential"),
    )
    lfs = models.BooleanField(_("Load Git LFS files"), default=False, help_text=_("Large files stored with Git LFS"))
    description = models.TextField(_("Description"), blank=True, max_length=500)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)
    # Last connection check (button "Test connection" or view "Content")
    checked_at = models.DateTimeField(null=True, blank=True, editable=False)
    check_ok = models.BooleanField(null=True, editable=False)
    check_message = models.CharField(max_length=500, blank=True, editable=False)
    # Last check with ansible-lint (runs.lint): commit, time, job, findings
    lint_result = models.JSONField(default=dict, blank=True, editable=False)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_repository_name")]

    def __str__(self) -> str:
        return self.name

    def store_check(self, ok: bool, message: str) -> None:
        from django.utils import timezone

        self.checked_at, self.check_ok, self.check_message = timezone.now(), ok, message[:500]
        type(self).objects.filter(pk=self.pk).update(
            checked_at=self.checked_at, check_ok=ok, check_message=self.check_message
        )
