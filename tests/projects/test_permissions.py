import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404

from projects.models import Membership, Role
from projects.permissions import ACTIONS, can, get_project_or_404

MATRIX = {
    Role.GUEST: {"view"},
    Role.RUNNER: {"view", "run"},
    Role.MANAGER: {"view", "run", "edit"},
    Role.OWNER: {"view", "run", "edit", "manage_members", "delete"},
}


@pytest.mark.parametrize("role", list(MATRIX))
@pytest.mark.parametrize("action", ACTIONS)
def test_matrix(project, make_user, role, action):
    u = make_user("u")
    Membership.objects.create(project=project, user=u, role=role)
    assert can(u, project, action) is (action in MATRIX[role])


def test_non_member_cannot_anything(project, make_user):
    u = make_user("foreign")
    assert not any(can(u, project, a) for a in ACTIONS)


def test_superuser_can_everything(project, make_user):
    u = make_user("root", is_superuser=True)
    assert all(can(u, project, a) for a in ACTIONS)


def test_inactive_user_cannot(project):
    owner = project.memberships.get().user
    owner.is_active = False
    owner.save()
    assert not can(owner, project, "view")


def test_unknown_action_raises(project):
    with pytest.raises(ValueError):
        can(project.memberships.get().user, project, "fly")


def test_get_project_or_404(project, make_user):
    guest = make_user("visitor")
    Membership.objects.create(project=project, user=guest, role=Role.GUEST)
    assert get_project_or_404(guest, "web", "view") == project
    with pytest.raises(PermissionDenied):
        get_project_or_404(guest, "web", "edit")
    with pytest.raises(Http404):
        get_project_or_404(make_user("foreign"), "web", "view")
    with pytest.raises(Http404):
        get_project_or_404(guest, "gibtsnicht", "view")
