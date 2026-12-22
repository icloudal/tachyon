"""Provisioning-Callback: ein neuer Host startet sein Job-Template selbst"""

import pytest
from django.urls import reverse

from inventories.models import Inventory
from playbooks.models import Template
from repos.models import Repository
from runs.models import Run

from .conftest import PW

INV = "[web]\nweb-01 ansible_host=10.0.0.11\nweb-02 ansible_host=10.0.0.12\n10.0.0.13\n"


@pytest.fixture(autouse=True)
def no_queue(monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda r: None)


@pytest.fixture
def tpl(project):
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content=INV)
    return Template.objects.create(project=project, name="Base", repository=repo, playbook="site.yml", inventory=inv)


@pytest.fixture
def key(tpl):
    raw = tpl.new_callback_key()
    tpl.save()
    return raw


def call(client, tpl, key, ip="10.0.0.11"):
    return client.post(reverse("callback", args=[tpl.callback_uid]), {"key": key}, REMOTE_ADDR=ip)


def test_starts_run_for_calling_host(client, tpl, key):
    r = call(client, tpl, key)
    assert r.status_code == 201, r.content
    run = Run.objects.get()
    assert run.limit == "web-01" and run.mode == "run" and run.created_by is None
    assert r.json() == {"run": run.pk, "host": "web-01"}


def test_host_by_name_ip(client, tpl, key):
    assert call(client, tpl, key, ip="10.0.0.13").status_code == 201
    assert Run.objects.get().limit == "10.0.0.13"


def test_wrong_key_and_unknown_host(client, tpl, key):
    assert call(client, tpl, "falsch").status_code == 403
    assert call(client, tpl, key, ip="10.9.9.9").status_code == 400
    assert not Run.objects.exists()


def test_disabled_and_get(client, tpl, key):
    assert client.get(reverse("callback", args=[tpl.callback_uid])).status_code == 405
    tpl.callback_key_hash = ""
    tpl.save()
    assert call(client, tpl, key).status_code == 404


def test_no_second_run_while_active(client, tpl, key):
    assert call(client, tpl, key).status_code == 201
    r = call(client, tpl, key)
    assert r.status_code == 409 and Run.objects.count() == 1
    assert call(client, tpl, key, ip="10.0.0.12").status_code == 201


def test_audit(client, tpl, key):
    from audit.models import AuditEvent

    call(client, tpl, key)
    ev = AuditEvent.objects.filter(action="run.start").latest("pk")
    assert ev.data.get("via") == "callback" and ev.data.get("ip") == "10.0.0.11"


def test_manage_key_shows_once(client, tpl):
    client.login(username="owner", password=PW)
    r = client.post(reverse("playbooks:callback", args=["web", tpl.pk]), {"action": "enable"})
    html = r.content.decode()
    tpl.refresh_from_db()
    assert r.status_code == 200 and tpl.callback_key_hash and str(tpl.callback_uid) in html
    raw = html.split('data-callback-key="')[1].split('"')[0]
    assert tpl.check_callback_key(raw)
    assert raw not in client.get(reverse("playbooks:edit", args=["web", tpl.pk])).content.decode()
    client.post(reverse("playbooks:callback", args=["web", tpl.pk]), {"action": "disable"})
    tpl.refresh_from_db()
    assert not tpl.callback_key_hash


def test_too_many_wrong_keys_blocked(client, tpl, key, monkeypatch):
    from django.core.cache import cache

    from accounts import throttle

    cache.clear()
    monkeypatch.setattr(throttle, "MAX_KEY_FAILURES", 3)
    for _ in range(3):
        assert call(client, tpl, "falsch", ip="10.0.0.50").status_code == 403
    assert call(client, tpl, key, ip="10.0.0.50").status_code == 429
    assert call(client, tpl, key).status_code == 201  # andere IP nicht betroffen
    cache.clear()
