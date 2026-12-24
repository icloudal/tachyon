"""Project cards and start page of a project"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from projects.models import Membership, Role
from runs.models import Run

pytestmark = pytest.mark.django_db


def _login(client, make_user, project, role):
    user = make_user("ana")
    Membership.objects.create(project=project, user=user, role=role)
    client.force_login(user)
    return user


def test_cards_show_last_job_failures_and_size(client, make_user, project, django_assert_max_num_queries):
    _login(client, make_user, project, Role.GUEST)
    old = Run.objects.create(project=project, template_name="Old", status=Run.Status.FAILED)
    Run.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
    for status in (Run.Status.FAILED, Run.Status.SUCCESS):
        last = Run.objects.create(project=project, template_name="Patch", status=status)
    with django_assert_max_num_queries(40):
        r = client.get(reverse("projects:list"))
    card = r.context["cards"][0]
    assert card["last"].pk == last.pk
    assert "1 failure<" not in r.content.decode()  # Failures are on the start page of the project


def test_overview_shows_only_this_project(client, make_user, project):
    from projects.models import Project

    user = _login(client, make_user, project, Role.GUEST)
    other = Project.objects.create(name="Secret project", slug="secret")
    Membership.objects.create(project=other, user=user, role=Role.GUEST)
    Run.objects.create(project=project, template_name="Patch", status=Run.Status.SUCCESS)
    Run.objects.create(project=other, template_name="Foreign", status=Run.Status.FAILED)
    r = client.get(reverse("projects:detail", args=[project.slug]))
    html = r.content.decode()
    assert "Patch" in html and "Foreign" not in html
    assert all(w["project"] == project.pk for w in r.context["widgets"])
    # Edit and audit log for owners only
    assert reverse("projects:edit", args=[project.slug]) not in html


def test_empty_project_shows_steps_only_to_editors(client, make_user, project):
    user = _login(client, make_user, project, Role.MANAGER)
    url = reverse("projects:detail", args=[project.slug])
    r = client.get(url)
    assert [s.key for s in r.context["steps"]["steps"]] == ["repo", "credential", "inventory", "template", "run"]
    Membership.objects.filter(user=user).update(role=Role.GUEST)
    r = client.get(url)
    assert r.context["steps"] is None and "No jobs yet" in r.content.decode()


def test_overview_view_is_chosen_and_remembered(client, make_user, project):
    from dashboards.models import Dashboard

    user = _login(client, make_user, project, Role.GUEST)
    Run.objects.create(project=project, template_name="Patch", status=Run.Status.SUCCESS)
    url = reverse("projects:detail", args=[project.slug])
    # A young project shows the last day by itself, after that the choice of the person applies
    assert client.get(url).context["rng"].key == "24h"
    assert client.get(url, {"period": "30"}).context["rng"].key == "30" == client.get(url).context["rng"].key

    def types():
        return [w["type"] for w in client.get(url).context["widgets"]]

    start = types()
    client.get(url, {"view": "errors"})
    assert types() != start and client.get(url).context["view_now"]["key"] == "errors"
    board = Dashboard.objects.create(user=user, name="Mine", layout=[{"type": "note", "text": "Hello", "w": 6}])
    client.get(url, {"view": board.pk})
    assert types() == ["note"]
    # Dashboards of others or deleted ones: the start page
    foreign = Dashboard.objects.create(user=make_user("ben"), name="Foreign", layout=[])
    client.get(url, {"view": foreign.pk})
    assert types() == ["note"]
    board.delete()
    assert types() == start
    client.get(url, {"view": "../x"})
    assert types() == start


def test_own_project_home(client, make_user, project):
    import json

    from dashboards.models import ProjectHome
    from projects.models import Project

    user = _login(client, make_user, project, Role.GUEST)
    other = Project.objects.create(name="Second", slug="second")
    Membership.objects.create(project=other, user=user, role=Role.GUEST)
    for p in (project, other):
        Run.objects.create(project=p, template_name=f"Job {p.slug}", status=Run.Status.SUCCESS)
    url, edit = reverse("projects:detail", args=[project.slug]), reverse("projects:home_edit", args=[project.slug])
    html = client.get(edit).content.decode()
    assert 'data-widget-url="/dashboards/widget?project=' in html and "Errors per project" not in html
    # Another project slipped in does not count: this is always about the current one
    layout = json.dumps([{"type": "recent", "w": 24, "h": 10, "x": 0, "y": 0, "project": other.pk}])
    assert client.post(edit, {"layout": layout, "color": "5", "refresh": "0"}).status_code == 302
    r = client.get(url)
    assert [w["type"] for w in r.context["widgets"]] == ["recent"] and r.context["color"] == "5"
    assert "Job second" not in r.content.decode() and f"Job {project.slug}" in r.content.decode()
    assert ProjectHome.objects.get(user=user).layout[0]["project"] is None
    # Only for this person and only for this project
    assert len(client.get(reverse("projects:detail", args=[other.slug])).context["widgets"]) > 5
    r = client.post(edit, {"layout": "broken", "color": "5", "refresh": "0"})
    assert r.status_code == 422 and [w["type"] for w in r.context["widgets"]] == ["recent"]
    client.post(reverse("projects:home_reset", args=[project.slug]))
    assert len(client.get(url).context["widgets"]) > 5
    # Projects of others stay hidden
    hidden = Project.objects.create(name="Secret", slug="secret")
    assert client.get(reverse("projects:home_edit", args=[hidden.slug])).status_code == 404
    r = client.post(reverse("dashboards:widget") + "?project=secret", {"type": "recent"})
    assert r.status_code == 404
