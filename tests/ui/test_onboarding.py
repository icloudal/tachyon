import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from projects.models import Membership, Project, Role
from ui import onboarding

PW = "Very-secure-password-42"


@pytest.fixture
def admin(db):
    return get_user_model().objects.create_user(username="admin", password=PW, is_staff=True)


def keys_done(user):
    return {s.key: s.done for s in onboarding.steps(user)}


def test_new_admin_sees_all_open(client, admin):
    client.login(username="admin", password=PW)
    html = client.get("/").content.decode()
    assert "Getting started" in html and reverse("projects:create") in html
    assert keys_done(admin) == {"mfa": False, "project": False}


def test_steps_follow_project_state(admin):
    from repos.models import Repository

    p = Project.objects.create(name="Web", slug="web", created_by=admin)
    Membership.objects.create(project=p, user=admin, role=Role.OWNER)
    done = keys_done(admin)
    assert done["project"] and not done["repo"] and not done["run"]
    Repository.objects.create(project=p, name="r", url="https://gitlab.example.com/a.git")
    assert keys_done(admin)["repo"]
    ctx = onboarding.context(admin)
    assert ctx["current"] == "mfa" and ctx["done"] == 2


def test_operator_sees_short_list(db):
    u = get_user_model().objects.create_user(username="op", password=PW)
    owner = get_user_model().objects.create_user(username="o", password=PW)
    p = Project.objects.create(name="Web", slug="web", created_by=owner)
    Membership.objects.create(project=p, user=u, role=Role.RUNNER)
    assert [s.key for s in onboarding.steps(u)] == ["mfa", "project", "run"]


def test_hide_and_show(client, admin):
    client.login(username="admin", password=PW)
    assert client.get(reverse("onboarding_hide")).status_code == 405
    client.post(reverse("onboarding_hide"))
    admin.refresh_from_db()
    assert admin.onboarding_hidden and onboarding.context(admin) is None
    assert (
        "Getting started" not in client.get("/").content.decode()
        or "Create a project" in client.get("/").content.decode()
    )
    client.post(reverse("onboarding_hide"), {"show": "1"})
    admin.refresh_from_db()
    assert not admin.onboarding_hidden


def test_help_page(client, admin):
    client.login(username="admin", password=PW)
    html = client.get(reverse("help")).content.decode()
    assert "Job template" in html and "Maintainer" in html
    assert reverse("help") in client.get("/").content.decode()
