from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class Dashboard(models.Model):
    """Eigene Übersicht einer Person: Widgets in ihrer Reihenfolge mit Grösse und Einstellungen"""

    PERIODS = [
        ("", _("Zuletzt gewählt")),
        ("24h", _("24 Std.")),
        ("7", _("7 Tage")),
        ("14", _("14 Tage")),
        ("30", _("30 Tage")),
        ("90", _("90 Tage")),
    ]
    REFRESH = [(0, _("Aus")), (30, _("30 Sekunden")), (60, _("1 Minute")), (300, _("5 Minuten"))]

    SLIDES = [
        (0, _("Nicht zeigen")),
        (10, _("10 Sekunden")),
        (30, _("30 Sekunden")),
        (60, _("1 Minute")),
        (300, _("5 Minuten")),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dashboards")
    name = models.CharField(_("Name"), max_length=60)
    layout = models.JSONField(default=list)
    period = models.CharField(_("Zeitraum"), max_length=4, choices=PERIODS, blank=True, default="")
    refresh = models.PositiveIntegerField(_("Automatisch aktualisieren"), choices=REFRESH, default=0)
    # Leitfarbe der Diagramme; die Werte entsprechen query.COLORS
    COLORS = [
        ("1", _("Petrol")), ("2", _("Orange")), ("3", _("Blau")), ("4", _("Gelb")),
        ("5", _("Pink")), ("6", _("Violett")), ("7", _("Grün")), ("8", _("Türkis")),
        ("9", _("Hellblau")), ("10", _("Indigo")), ("11", _("Magenta")), ("12", _("Weinrot")),
        ("13", _("Braun")), ("14", _("Limette")), ("15", _("Grau")),
    ]  # fmt: skip
    color = models.CharField(_("Farbe"), max_length=2, choices=COLORS, default="1")
    slide = models.PositiveIntegerField(_("In der Diashow"), choices=SLIDES, default=30)
    share_project = models.ForeignKey(
        "projects.Project", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name=_("Mit Projekt teilen"),
    )  # fmt: skip
    share_team = models.ForeignKey(
        "teams.Team", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name=_("Mit Team teilen"),
    )  # fmt: skip
    share_edit = models.BooleanField(_("Andere dürfen bearbeiten"), default=False)
    # Die angepasste Übersicht einer Person: steht an der Stelle der mitgelieferten. Gelöscht erscheint wieder jene
    is_overview = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="unique_dashboard_name"),
            models.UniqueConstraint(fields=["user"], condition=Q(is_overview=True), name="one_overview_per_user"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_shared(self) -> bool:
        return bool(self.share_project_id or self.share_team_id)

    def may_edit(self, user) -> bool:
        """Aufruf nur mit einem Dashboard, das die Person sehen darf (visible_to)"""
        return self.user_id == user.pk or (self.is_shared and self.share_edit)


def visible_to(user):
    """Eigene und mit einem Projekt oder Team der Person geteilte. Die Daten darin folgen immer ihren eigenen Rechten"""
    from projects.permissions import visible_projects

    return Dashboard.objects.filter(
        Q(user=user) | Q(share_project__in=visible_projects(user)) | Q(share_team__members__user=user)
    ).distinct()


class HomeDashboard(models.Model):
    """Startseite einer Person: ein eigenes oder ein geteiltes Dashboard"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    board = models.ForeignKey(Dashboard, on_delete=models.CASCADE, related_name="+")

    def __str__(self) -> str:
        return f"{self.user_id}: {self.board_id}"


class Alert(models.Model):
    """Meldet über die Kanäle des Projekts, wenn ein Messwert eine Grenze über- oder unterschreitet"""

    class State(models.TextChoices):
        OK = "ok", _("In Ordnung")
        FIRING = "firing", _("Ausgelöst")

    HOURS = [(1, _("letzte Stunde")), (6, _("letzte 6 Stunden")), (24, _("letzte 24 Std.")), (168, _("letzte 7 Tage"))]
    DIRECTIONS = [("above", _("über")), ("below", _("unter"))]

    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="alerts")
    name = models.CharField(_("Name"), max_length=100)
    metric = models.CharField(_("Messwert"), max_length=10)
    direction = models.CharField(_("Meldung, wenn der Wert"), max_length=5, choices=DIRECTIONS, default="above")
    threshold = models.FloatField(_("Grenze"), help_text=_("Quote in Prozent, Dauer in Minuten, sonst eine Anzahl"))
    hours = models.PositiveIntegerField(_("Zeitraum"), choices=HOURS, default=24)
    template = models.CharField(_("Job-Template enthält"), max_length=100, blank=True)
    inventory = models.CharField(_("Inventory enthält"), max_length=100, blank=True)
    min_jobs = models.PositiveIntegerField(
        _("Erst ab so vielen Jobs"),
        default=1,
        help_text=_("Für Quote und Dauer: verhindert Meldungen wegen eines einzelnen Jobs"),
    )
    enabled = models.BooleanField(_("Aktiv"), default=True)
    state = models.CharField(max_length=8, choices=State.choices, default=State.OK, editable=False)
    value = models.FloatField(null=True, editable=False)
    changed_at = models.DateTimeField(null=True, editable=False)
    checked_at = models.DateTimeField(null=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_alert_name")]

    def __str__(self) -> str:
        return self.name
