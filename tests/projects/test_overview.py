"""Projektkarten und Startseite eines Projekts"""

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
    old = Run.objects.create(project=project, template_name="Alt", status=Run.Status.FAILED)
    Run.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
    for status in (Run.Status.FAILED, Run.Status.SUCCESS):
        last = Run.objects.create(project=project, template_name="Patch", status=status)
    with django_assert_max_num_queries(40):
        r = client.get(reverse("projects:list"))
    card = r.context["cards"][0]
    assert card["last"].pk == last.pk and card["failed"] == 1 and len(card["recent"]) == 3
    assert "1 Fehler<" in r.content.decode()


def test_overview_shows_only_this_project(client, make_user, project):
    from projects.models import Project

    user = _login(client, make_user, project, Role.GUEST)
    other = Project.objects.create(name="Geheimprojekt", slug="geheim")
    Membership.objects.create(project=other, user=user, role=Role.GUEST)
    Run.objects.create(project=project, template_name="Patch", status=Run.Status.SUCCESS)
    Run.objects.create(project=other, template_name="Fremd", status=Run.Status.FAILED)
    r = client.get(reverse("projects:detail", args=[project.slug]))
    html = r.content.decode()
    assert "Patch" in html and "Fremd" not in html
    assert all(w["project"] == project.pk for w in r.context["widgets"])
    # Bearbeiten und Prüfprotokoll nur für Owner
    assert reverse("projects:edit", args=[project.slug]) not in html


def test_empty_project_shows_steps_only_to_editors(client, make_user, project):
    user = _login(client, make_user, project, Role.MANAGER)
    url = reverse("projects:detail", args=[project.slug])
    r = client.get(url)
    assert [s.key for s in r.context["steps"]["steps"]] == ["repo", "credential", "inventory", "template", "run"]
    Membership.objects.filter(user=user).update(role=Role.GUEST)
    r = client.get(url)
    assert r.context["steps"] is None and "Noch keine Jobs" in r.content.decode()
