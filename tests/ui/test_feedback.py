"""After every save feedback appears, without every view having to think of it"""

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from tests.workflows.conftest import PW, make_user, project  # noqa: F401
from ui.feedback import text_for
from workflows.models import Workflow

pytestmark = pytest.mark.django_db


def said(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


def test_create_update_delete(client, project):  # noqa: F811
    assert client.login(username="owner", password=PW)
    r = client.post(reverse("workflows:create", args=["web"]), {"name": "Patch day"})
    assert said(r) == ["“Patch day” created"]
    page = client.get(r["Location"]).content.decode()
    assert 'class="toasts"' in page and "“Patch day” created" in page
    # Only once, and an error message in the form is not a success
    assert 'class="toasts"' not in client.get(r["Location"]).content.decode()
    wf = Workflow.objects.get()
    assert not said(client.post(reverse("workflows:edit", args=["web", wf.pk]), {"name": ""}))
    r = client.post(reverse("workflows:delete", args=["web", wf.pk]))
    assert "“Patch day” deleted" in said(r)


def test_texts():
    assert text_for("team.grant", "Ops") == "Saved" and text_for("schedule.update", "") == "Saved"
    assert text_for("card.move", "x") == text_for("run.start", "x") == text_for("login.mfa", "x") == ""


def test_login_shows_no_feedback(client, project):  # noqa: F811
    r = client.post(reverse("login"), {"username": "owner", "password": PW})
    assert not said(r)
