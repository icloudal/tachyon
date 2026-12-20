import pytest
from django.contrib.auth import get_user_model
from django.db import Error, connection, transaction
from django.test import RequestFactory

from audit.models import AuditEvent, AuditImmutableError
from audit.record import mask, record


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(username="ana", password="Sehr-sicheres-Passwort-42")


def test_record_creates_event(user):
    req = RequestFactory().get("/", REMOTE_ADDR="192.0.2.10")
    e = record("project.create", actor=user, target="web", data={"name": "Web"}, request=req)
    e.refresh_from_db()
    assert e.action == "project.create"
    assert e.actor_id == user.pk
    assert e.actor_name == "ana"
    assert e.ip == "192.0.2.10"
    assert e.data == {"name": "Web"}
    assert e.created_at is not None


def test_mask_nested_secrets():
    data = {"password": "x", "nested": {"api_token": "y", "ok": 1}, "items": [{"Secret": "z"}], "ssh_key": "k"}
    assert mask(data) == {
        "password": "***",
        "nested": {"api_token": "***", "ok": 1},
        "items": [{"Secret": "***"}],
        "ssh_key": "***",
    }


def test_record_masks(user):
    e = record("credential.create", actor=user, data={"vault_password": "geheim"})
    e.refresh_from_db()
    assert "geheim" not in str(e.data)


def test_orm_update_and_delete_blocked(user):
    e = record("x", actor=user)
    e.action = "y"
    with pytest.raises(AuditImmutableError):
        e.save()
    with pytest.raises(AuditImmutableError):
        e.delete()
    with pytest.raises(AuditImmutableError):
        AuditEvent.objects.filter(pk=e.pk).update(action="y")
    with pytest.raises(AuditImmutableError):
        AuditEvent.objects.filter(pk=e.pk).delete()


def test_sql_update_and_delete_blocked(user):
    e = record("x", actor=user)
    for sql in (
        "UPDATE audit_auditevent SET action='y' WHERE id=%s",
        "DELETE FROM audit_auditevent WHERE id=%s",
    ):
        with pytest.raises(Error), transaction.atomic(), connection.cursor() as c:
            c.execute(sql, [e.pk])
    assert AuditEvent.objects.get(pk=e.pk).action == "x"


def test_event_survives_user_deletion(user):
    e = record("x", actor=user)
    user.delete()
    assert AuditEvent.objects.get(pk=e.pk).actor_name == "ana"
