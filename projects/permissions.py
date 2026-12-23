"""Wer darf was in einem Projekt

Nicht-Mitglieder bekommen 404 statt 403, damit sich Projektnamen nicht erraten lassen
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils.translation import gettext as _

from projects.models import Membership, Project, ProjectAlias, Role

ACTIONS = ("view", "run", "edit", "manage_members", "delete")

_ALLOWED = {
    Role.GUEST: {"view"},
    Role.RUNNER: {"view", "run"},
    Role.MANAGER: {"view", "run", "edit"},
    Role.OWNER: set(ACTIONS),
}


RANK = {Role.GUEST: 1, Role.RUNNER: 2, Role.MANAGER: 3, Role.OWNER: 4}


def role_of(user, project) -> str | None:
    """Höchste Rolle aus direkter Mitgliedschaft und den Teams der Person"""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return None
    from teams.models import TeamGrant

    roles = list(Membership.objects.filter(project=project, user=user).values_list("role", flat=True))
    roles += TeamGrant.objects.filter(project=project, team__members__user=user).values_list("role", flat=True)
    return max(roles, key=lambda r: RANK[Role(r)]) if roles else None


def can(user, project, action: str) -> bool:
    if action not in ACTIONS:
        raise ValueError(f"Unbekannte Aktion: {action}")
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser:
        return True
    role = role_of(user, project)
    return role is not None and action in _ALLOWED[Role(role)]


def find(slug: str) -> Project | None:
    """Projekt zu einem Kurznamen, auch zu einem früheren. Prüft keine Rechte"""
    project = Project.objects.filter(slug=slug).first()
    if project is None:
        alias = ProjectAlias.objects.filter(slug=slug).select_related("project").first()
        project = alias.project if alias else None
    return project


def get_project_or_404(user, slug: str, action: str) -> Project:
    project = find(slug)
    if project is None or not can(user, project, "view"):
        raise Http404(_("Projekt nicht gefunden"))
    if not can(user, project, action):
        raise PermissionDenied
    return project


def visible_projects(user):
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return Project.objects.none()
    if user.is_superuser:
        return Project.objects.all()
    from django.db.models import Q

    return Project.objects.filter(Q(memberships__user=user) | Q(team_grants__team__members__user=user)).distinct()
