"""Teams: Gruppen von Benutzern mit einer Rolle pro Projekt. Mitglieder von Hand oder automatisch aus einer
Gruppe im Identity Provider (Entra ID, Keycloak, LDAP/AD), abgeglichen bei jeder Anmeldung"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from projects.models import Project, Role


class Team(models.Model):
    name = models.CharField(_("Name"), max_length=100, unique=True)
    description = models.CharField(_("Beschreibung"), max_length=300, blank=True)
    sso_group = models.CharField(
        _("Gruppe im Identity Provider"),
        max_length=500,
        blank=True,
        help_text=_(
            "Entra ID: Objekt-ID der Gruppe. Keycloak: Gruppenname, z. B. /ansible-admins. LDAP/AD: DN der Gruppe. "
            "Leer = Mitglieder nur von Hand"
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class TeamMember(models.Model):
    class Source(models.TextChoices):
        MANUAL = "manual", _("von Hand")
        SYNC = "sync", _("aus der Gruppe")

    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="team_memberships")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["team", "user"], name="unique_team_member")]

    def __str__(self) -> str:
        return f"{self.user} in {self.team}"


class TeamGrant(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="grants")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="team_grants")
    role = models.CharField(_("Rolle"), max_length=10, choices=Role.choices, default=Role.GUEST)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["team", "project"], name="unique_team_grant")]

    def __str__(self) -> str:
        return f"{self.team} → {self.project}: {self.role}"
