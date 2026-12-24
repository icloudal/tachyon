"""Select lists in the audit log"""

import pytest
from django.urls import reverse

from audit.record import mask, record

pytestmark = pytest.mark.django_db


def test_people_only_from_the_visible_part(client):
    from django.contrib.auth import get_user_model

    from projects.models import Membership, Project, Role

    owner, foreign = (get_user_model().objects.create_user(n, password="x" * 14) for n in ("ana", "foreign"))
    project = Project.objects.create(name="Web", slug="web")
    Membership.objects.create(project=project, user=owner, role=Role.OWNER)
    record("run.start", actor=owner, project=project)
    record("settings.update", actor=foreign)
    client.force_login(owner)
    r = client.get(reverse("audit:project", args=[project.slug]))
    assert list(r.context["people"]) == ["ana"] and list(r.context["actions"]) == ["run.start"]
    assert "foreign" not in r.content.decode()


def test_yes_or_no_is_not_masked():
    assert mask({"secret_changed": True, "secret": "x", "token": ""}) == {
        "secret_changed": True,
        "secret": "***",
        "token": "***",
    }
