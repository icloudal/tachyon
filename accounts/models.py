from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    display_name = models.CharField(_("Anzeigename"), max_length=150, blank=True)
    # Leer: Sprache des Browsers
    language = models.CharField(_("Sprache"), max_length=10, blank=True, choices=settings.LANGUAGES)
    # Checkliste «Erste Schritte» auf der Übersicht ausgeblendet
    onboarding_hidden = models.BooleanField(default=False)
    # Angeheftete Seiten in der Navigation, als Namen der Adressen (z. B. «runs:list»)
    nav_pins = models.JSONField(default=list, blank=True)
    # Gruppen der Navigation, die jemand selbst auf- oder zugeklappt hat: {"resources": true}
    nav_groups = models.JSONField(default=dict, blank=True)
    # Projektfilter der Dashboards, leer = alle Projekte
    dashboard_project = models.ForeignKey(
        "projects.Project", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    def __str__(self) -> str:
        return self.display_name or self.get_username()
