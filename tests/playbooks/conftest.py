import pytest
from django.contrib.auth import get_user_model

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def make_user(db):
    def _make(name, **kw):
        return get_user_model().objects.create_user(username=name, password=PW, **kw)

    return _make


@pytest.fixture
def project(make_user):
    from projects.models import Membership, Project, Role

    owner = make_user("owner")
    p = Project.objects.create(name="Web", slug="web", created_by=owner)
    Membership.objects.create(project=p, user=owner, role=Role.OWNER)
    return p
