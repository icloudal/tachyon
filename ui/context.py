from datetime import timedelta

from django.utils import timezone

from accounts.fresh import RECENT_LOGIN, recent_login
from projects.permissions import can, find
from tachyon import branding


def branding_context(request):
    return {"APP_NAME": branding.APP_NAME, "APP_AUTHOR": branding.APP_AUTHOR, "APP_VERSION": branding.APP_VERSION}


LAST_PROJECT = "tachyon_last_project"


def current_project(request):
    """Active project from the URL. On pages without a project (overview, administration) the one opened last stays, so
    that the navigation does not change. Always only if the user may (still) see it"""
    if not getattr(request.user, "is_authenticated", False):
        return {"current_project": None}
    match = getattr(request, "resolver_match", None)
    slug = match.kwargs.get("slug") if match else None
    from_url = bool(slug)
    if not slug and hasattr(request, "session"):
        slug = request.session.get(LAST_PROJECT)
    if not slug:
        return {"current_project": None}
    project = find(slug)
    if project is None or not can(request.user, project, "view"):
        if not from_url and hasattr(request, "session"):
            request.session.pop(LAST_PROJECT, None)
        return {"current_project": None}
    if from_url and request.session.get(LAST_PROJECT) != project.slug:
        request.session[LAST_PROJECT] = project.slug
    from runs.models import FailedSeen, Run

    # Failed jobs of the last 24 h that this person has not marked as read yet
    since = timezone.now() - timedelta(hours=24)
    seen = FailedSeen.objects.filter(user=request.user, project=project).values_list("seen_at", flat=True).first()
    failed = Run.objects.filter(
        project=project,
        status__in=[Run.Status.FAILED, Run.Status.ERROR],
        created_at__gte=max(since, seen) if seen else since,
    ).count()
    from schedules.views import drift_count
    from workflows.engine import waiting_for

    return {
        "current_project": project,
        "nav_failed_jobs": failed,
        "nav_drift": drift_count(project),
        "nav_may_edit": can(request.user, project, "edit"),
        "nav_approvals": waiting_for(request.user, project),
    }


def nav_state(request):
    """Mini navigation from the cookie, so that the page already arrives rendered correctly (no jumping)"""
    theme = request.COOKIES.get("tachyon_theme")
    data = {
        "nav_mini": request.COOKIES.get("tachyon_nav") == "mini",
        "theme": theme if theme in ("dark", "light") else "",
    }
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        data |= {"recent": recent_login(request), "minutes": RECENT_LOGIN // 60}
    if user is not None and user.is_authenticated and user.is_superuser:
        from backups.models import problem_count
        from components.models import unseen_count

        data["components_alert"] = unseen_count(user)
        data["backups_alert"] = problem_count()
    return data
