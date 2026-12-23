"""Teams: Rolle pro Projekt für alle Mitglieder, Abgleich mit Gruppen aus OIDC und LDAP"""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from audit.models import AuditEvent
from projects.models import Membership, Project, Role
from projects.permissions import can, role_of, visible_projects
from teams.models import Team, TeamGrant, TeamMember
from teams.sync import sync_user

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def setup(db):
    U = get_user_model()
    admin = U.objects.create_superuser(username="admin", password=PW)
    ana = U.objects.create_user(username="ana", password=PW)
    p = Project.objects.create(name="Web", slug="web")
    q = Project.objects.create(name="Datenbank", slug="db")
    t = Team.objects.create(name="Linux-Admins", sso_group="CN=Linux-Admins,OU=Gruppen,DC=firma,DC=local")
    TeamGrant.objects.create(team=t, project=p, role=Role.MANAGER)
    return admin, ana, p, q, t


def test_team_grants_role(setup):
    _, ana, p, q, t = setup
    assert role_of(ana, p) is None and not can(ana, p, "view")
    TeamMember.objects.create(team=t, user=ana)
    assert role_of(ana, p) == Role.MANAGER and can(ana, p, "edit") and not can(ana, p, "manage_members")
    assert list(visible_projects(ana)) == [p]


def test_highest_role_wins(setup):
    _, ana, p, q, t = setup
    TeamMember.objects.create(team=t, user=ana)
    Membership.objects.create(project=p, user=ana, role=Role.GUEST)
    assert role_of(ana, p) == Role.MANAGER
    Membership.objects.filter(project=p, user=ana).update(role=Role.OWNER)
    assert role_of(ana, p) == Role.OWNER


def test_sync_adds_and_removes_only_synced(setup):
    _, ana, p, q, t = setup
    manual = Team.objects.create(name="Von Hand", sso_group="cn=andere")
    TeamMember.objects.create(team=manual, user=ana, source="manual")
    added, removed = sync_user(ana, ["cn=linux-admins,ou=gruppen,dc=firma,dc=local"], "ldap")
    assert added == ["Linux-Admins"] and TeamMember.objects.get(team=t, user=ana).source == "sync"
    added, removed = sync_user(ana, [], "ldap")
    assert removed == ["Linux-Admins"] and not TeamMember.objects.filter(team=t, user=ana).exists()
    assert TeamMember.objects.filter(team=manual, user=ana).exists()  # von Hand bleibt
    assert AuditEvent.objects.filter(action="team.sync").count() == 2


def test_oidc_login_syncs_groups(setup, settings):
    _, ana, p, q, t = setup
    from sso.models import ExternalIdentity
    from sso.oidc import user_for_claims

    t.sso_group = "6f1c2f4e-0000-4000-8000-000000000001"
    t.save()
    settings.TACHYON_OIDC = {
        "create_users": False,
        "username_claim": "preferred_username",
        "allowed_domains": [],
        "groups_claim": "groups",
    }
    ExternalIdentity.objects.create(user=ana, provider="oidc", issuer="https://idp", subject="s1")
    user, _ = user_for_claims({"iss": "https://idp", "sub": "s1", "groups": ["6F1C2F4E-0000-4000-8000-000000000001"]})
    assert can(user, p, "edit")


def test_admin_ui(client, setup):
    admin, ana, p, q, t = setup
    client.login(username="admin", password=PW)
    r = client.post(reverse("teams:create"), {"name": "DBA", "sso_group": "/dba"})
    team = Team.objects.get(name="DBA")
    assert r["Location"] == reverse("teams:edit", args=[team.pk])
    client.post(reverse("teams:member_add", args=[team.pk]), {"user": ana.pk})
    client.post(reverse("teams:grant_set", args=[team.pk]), {"project": q.pk, "role": "runner"})
    assert can(ana, q, "run") and not can(ana, q, "edit")
    client.post(reverse("teams:grant_set", args=[team.pk]), {"project": q.pk, "role": "guest"})
    assert not can(ana, q, "run")
    html = client.get(reverse("projects:members", args=["db"])).content.decode()
    assert "DBA" in html and "ana" in html
    g = TeamGrant.objects.get(team=team)
    client.post(reverse("teams:grant_remove", args=[team.pk, g.pk]))
    assert not can(ana, q, "view")
    client.login(username="ana", password=PW)
    assert client.get(reverse("teams:list")).status_code == 403
