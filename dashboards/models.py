from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class Dashboard(models.Model):
    """Overview of a person: widgets in their order with size and settings"""

    PERIODS = [
        ("", _("Last selected")),
        ("24h", _("24 h")),
        ("7", _("7 days")),
        ("14", _("14 days")),
        ("30", _("30 days")),
        ("90", _("90 days")),
    ]
    REFRESH = [(0, _("Off")), (30, _("30 seconds")), (60, _("1 minute")), (300, _("5 minutes"))]

    SLIDES = [
        (0, _("Do not show")),
        (10, _("10 seconds")),
        (30, _("30 seconds")),
        (60, _("1 minute")),
        (300, _("5 minutes")),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dashboards")
    name = models.CharField(_("Name"), max_length=60)
    layout = models.JSONField(default=list)
    period = models.CharField(_("Period"), max_length=4, choices=PERIODS, blank=True, default="")
    refresh = models.PositiveIntegerField(_("Refresh automatically"), choices=REFRESH, default=0)
    # Main color of the charts; the values match query.COLORS
    COLORS = [
        ("1", _("Teal")), ("2", _("Orange")), ("3", _("Blue")), ("4", _("Yellow")),
        ("5", _("Pink")), ("6", _("Violet")), ("7", _("Green")), ("8", _("Turquoise")),
        ("9", _("Light blue")), ("10", _("Indigo")), ("11", _("Magenta")), ("12", _("Burgundy")),
        ("13", _("Brown")), ("14", _("Lime")), ("15", _("Gray")),
    ]  # fmt: skip
    color = models.CharField(_("Colour"), max_length=2, choices=COLORS, default="1")
    slide = models.PositiveIntegerField(_("In the slideshow"), choices=SLIDES, default=30)
    share_project = models.ForeignKey(
        "projects.Project", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name=_("Share with project"),
    )  # fmt: skip
    share_team = models.ForeignKey(
        "teams.Team", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name=_("Share with team"),
    )  # fmt: skip
    share_edit = models.BooleanField(_("Others may edit"), default=False)
    # The customized overview of a person: takes the place of the built-in one. When deleted, that one appears again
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
        """Call only with a dashboard the person may see (visible_to)"""
        return self.user_id == user.pk or (self.is_shared and self.share_edit)


def visible_to(user):
    """Own ones and those shared with a project or team of the person. The data in them always follows their own
    permissions"""
    from projects.permissions import visible_projects

    return Dashboard.objects.filter(
        Q(user=user) | Q(share_project__in=visible_projects(user)) | Q(share_team__members__user=user)
    ).distinct()


class HomeDashboard(models.Model):
    """Home page of a person: an own or a shared dashboard"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    board = models.ForeignKey(Dashboard, on_delete=models.CASCADE, related_name="+")

    def __str__(self) -> str:
        return f"{self.user_id}: {self.board_id}"


class ProjectHome(models.Model):
    """Start page of a project the way a person set it up. Without an entry the built-in one applies"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="+")
    # View chosen last: empty = start page, else the name of a template or the number of a dashboard
    view = models.CharField(max_length=20, blank=True, default="")
    # Own layout, always without a project: it is this one
    layout = models.JSONField(null=True, blank=True)
    color = models.CharField(_("Colour"), max_length=2, choices=Dashboard.COLORS, default="8")
    refresh = models.PositiveIntegerField(_("Refresh automatically"), choices=Dashboard.REFRESH, default=60)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "project"], name="one_home_per_project")]

    def __str__(self) -> str:
        return f"{self.user_id}: {self.project_id}"


class Alert(models.Model):
    """Reports through the channels of the project when a metric goes above or below a threshold"""

    class State(models.TextChoices):
        OK = "ok", _("OK")
        FIRING = "firing", _("Firing")

    HOURS = [(1, _("last hour")), (6, _("last 6 hours")), (24, _("last 24 h")), (168, _("last 7 days"))]
    DIRECTIONS = [("above", _("above")), ("below", _("below"))]

    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="alerts")
    name = models.CharField(_("Name"), max_length=100)
    metric = models.CharField(_("Metric"), max_length=10)
    direction = models.CharField(_("Notify when the value is"), max_length=5, choices=DIRECTIONS, default="above")
    threshold = models.FloatField(
        _("Threshold"), help_text=_("Rate in percent, duration in minutes, otherwise a count")
    )
    hours = models.PositiveIntegerField(_("Period"), choices=HOURS, default=24)
    template = models.CharField(_("Job template contains"), max_length=100, blank=True)
    inventory = models.CharField(_("Inventory contains"), max_length=100, blank=True)
    min_jobs = models.PositiveIntegerField(
        _("Only from this many jobs"),
        default=1,
        help_text=_("For rate and duration: prevents notifications because of a single job"),
    )
    enabled = models.BooleanField(_("Active"), default=True)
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
