import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from audit.models import AuditEvent
from backups import service

pytestmark = pytest.mark.django_db(transaction=True)
PW = "Very-secure-password-42"


@pytest.fixture(autouse=True)
def backup_dir(tmp_path, settings):
    settings.TACHYON_BACKUP_DIR = str(tmp_path / "backups")
    settings.TACHYON_BACKUP_KEEP = 10


@pytest.fixture
def admin(client):
    u = get_user_model().objects.create_superuser(username="admin", password=PW)
    client.force_login(u)
    return u


def test_only_superuser(client):
    get_user_model().objects.create_user(username="ana", password=PW, is_staff=True)
    client.login(username="ana", password=PW)
    assert client.get(reverse("backups:list")).status_code == 404
    assert client.post(reverse("backups:create")).status_code == 404


def test_create_list_download_delete(client, admin):
    r = client.post(reverse("backups:create"))
    assert r.status_code == 302
    b = service.list_backups()[0]
    html = client.get(reverse("backups:list")).content.decode()
    assert b.name in html and "Manual" in html
    d = client.get(reverse("backups:download", args=[b.name]))
    assert d.status_code == 200 and d["Content-Disposition"].endswith(f'"{b.name}"')
    assert b"".join(d.streaming_content).startswith(service.MAGIC)
    assert client.get(reverse("backups:create")).status_code == 405
    client.post(reverse("backups:delete", args=[b.name]))
    assert service.list_backups() == []
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"backup.created", "backup.downloaded", "backup.deleted"} <= actions


def test_traversal_name_404(client, admin):
    assert client.get(reverse("backups:download", args=["..%2F..%2Fetc%2Fpasswd"])).status_code == 404


def test_restore_requires_password_and_confirmation(client, admin, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "restore", lambda info, **k: calls.append(info.name))
    client.post(reverse("backups:create"))
    name = service.list_backups()[0].name
    url = reverse("backups:restore", args=[name])
    assert client.post(url, {"password": "wrong", "confirm": "RESTORE"}).status_code == 200
    assert client.post(url, {"password": PW, "confirm": "ja"}).status_code == 200
    assert calls == []
    r = client.post(url, {"password": PW, "confirm": "RESTORE"})
    assert r.status_code == 302 and calls == [name]
    assert "restored. Please sign in again" in client.get(r["Location"]).content.decode()
    assert AuditEvent.objects.filter(action="backup.restored").exists()


def test_scheduled_backup_task_rotates(settings, monkeypatch):
    from backups.tasks import scheduled_backup

    monkeypatch.setattr(service, "due", lambda now=None: True)
    settings.TACHYON_BACKUP_KEEP = 2
    for _ in range(3):
        scheduled_backup()
    infos = service.list_backups()
    assert len(infos) == 2 and all(i.reason == "automatic" for i in infos)


def test_backup_due_at_configured_time(settings):
    from datetime import datetime

    from django.utils import timezone

    from systemconfig import runtime

    settings.TACHYON_BACKUP_TIME = "03:30"
    runtime.clear()
    tz = timezone.get_current_timezone()
    assert not service.due(datetime(2026, 12, 21, 3, 29, tzinfo=tz))
    assert service.due(datetime(2026, 12, 21, 3, 31, tzinfo=tz))
    # already ran automatically today after 03:30: not again; a backup by hand does not count
    from types import SimpleNamespace

    done = [SimpleNamespace(reason="automatic", created_at=datetime(2026, 12, 21, 3, 31, tzinfo=tz))]
    service_list = service.list_backups
    service.list_backups = lambda: done
    try:
        assert not service.due(datetime(2026, 12, 21, 3, 46, tzinfo=tz))
        done[0].reason = "manual"
        assert service.due(datetime(2026, 12, 21, 3, 46, tzinfo=tz))
    finally:
        service.list_backups = service_list


def test_backup_plan_editable_on_backups_page(client, admin):
    from systemconfig.models import ConfigValue

    html = client.get(reverse("backups:list")).content.decode()
    assert 'name="TACHYON_BACKUP_TIME"' in html and 'type="time"' in html
    # and only there: it is not in the settings a second time
    assert "TACHYON_BACKUP_TIME" not in client.get(reverse("systemconfig:settings")).content.decode()
    # the embedded form is sent to the settings, not to the backup page (GET only there)
    assert f'action="{reverse("systemconfig:settings")}"' in html
    session = client.session
    import time

    session["auth_at"] = time.time()
    session.save()
    r = client.post(
        reverse("systemconfig:settings"),
        {"group": "backups", "back": "backups", "TACHYON_BACKUP_TIME": "04:05", "TACHYON_BACKUP_KEEP": "5"},
    )
    assert r.status_code == 302 and r.url == reverse("backups:list")
    assert ConfigValue.objects.get(key="TACHYON_BACKUP_TIME").value == "04:05"
    r = client.post(
        reverse("systemconfig:settings"), {"group": "backups", "back": "backups", "TACHYON_BACKUP_TIME": "25:00"}
    )
    assert ConfigValue.objects.get(key="TACHYON_BACKUP_TIME").value == "04:05"
