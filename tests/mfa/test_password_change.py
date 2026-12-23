"""Eigenes Passwort ändern"""

import pytest
from django.test import Client
from django.urls import reverse

from accounts import throttle
from audit.models import AuditEvent

from .conftest import PW

pytestmark = pytest.mark.django_db
NEW = "Noch-ein-gutes-Passwort-77"


def send(client, current=PW, one=NEW, two=NEW):
    return client.post(reverse("mfa:password_change"), {"current": current, "password1": one, "password2": two})


def test_change_keeps_this_session_and_ends_others(client, ana):
    other = Client()
    client.force_login(ana)
    other.force_login(ana)
    assert send(client).status_code == 302
    ana.refresh_from_db()
    assert ana.check_password(NEW)
    assert client.get(reverse("mfa:setup")).status_code == 200
    assert other.get(reverse("mfa:setup")).status_code == 302
    event = AuditEvent.objects.get(action="user.password_change")
    assert event.actor_id == ana.pk and NEW not in str(event.data)


@pytest.mark.parametrize(
    ("current", "one", "two"),
    [("falsch", NEW, NEW), (PW, NEW, NEW + "x"), (PW, "kurz", "kurz"), (PW, PW, PW), ("", NEW, NEW)],
)
def test_rejected(client, ana, current, one, two):
    client.force_login(ana)
    r = send(client, current, one, two)
    assert r.status_code == 400 and r.context["password_form"].errors
    ana.refresh_from_db()
    assert ana.check_password(PW)


def test_locked_after_too_many_attempts(client, ana):
    client.force_login(ana)
    for _n in range(throttle.MAX_PER_USER):
        send(client, "falsch")
    assert send(client).status_code == 400  # richtig, aber gesperrt
    ana.refresh_from_db()
    assert ana.check_password(PW)


def test_not_for_single_sign_on(client, ana):
    ana.set_unusable_password()
    ana.save()
    client.force_login(ana)
    assert reverse("mfa:password_change") not in client.get(reverse("mfa:setup")).content.decode()
    assert send(client).status_code == 404
