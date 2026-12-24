from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    display_name = models.CharField(_("Display name"), max_length=150, blank=True)
    # Empty: language of the browser
    language = models.CharField(_("Language"), max_length=10, blank=True, choices=settings.LANGUAGES)
    # Checklist "First steps" hidden on the overview
    onboarding_hidden = models.BooleanField(default=False)
    # Pinned pages in the navigation, as URL names (e.g. "runs:list")
    nav_pins = models.JSONField(default=list, blank=True)
    # Project filter of the dashboards, empty = all projects
    dashboard_project = models.ForeignKey(
        "projects.Project", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    def __str__(self) -> str:
        return self.display_name or self.get_username()
