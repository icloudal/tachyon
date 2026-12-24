"""Update state per host: messages of the runner and view"""

import json
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from hosts import patches
from hosts.models import HostPatch, HostResult
from runner.callbacks.tachyon_patch import is_upgrade, read
from runs.executors import handle_event
from runs.models import Run

from .conftest import PW


@pytest.mark.parametrize(
    "module,args,expected",
    [
        ("apt", {"upgrade": "safe"}, True),
        ("apt", {"upgrade": "no", "name": "htop"}, False),
        ("apt", {"name": ["*"], "state": "latest"}, True),
        ("dnf", {"name": "*", "state": "latest"}, True),
        ("dnf", {"name": "nginx", "state": "latest"}, False),
        ("win_updates", {"category_names": ["SecurityUpdates"]}, True),
        ("win_updates", {"state": "searched"}, False),
        ("copy", {}, False),
    ],
)
def test_only_full_updates_count(module, args, expected):
    assert is_upgrade(module, args) is expected


def test_read_results():
    done = {"installed_update_count": 4, "reboot_required": True, "changed": True}
    assert read("win_updates", {}, done, False) == {"patched": True, "count": 4, "reboot": True}
    assert "patched" not in read("win_updates", {}, done, True)  # Check mode installs nothing
    assert read("apt", {"upgrade": "dist"}, {"failed": True}, False) == {"failed": True}
    waiting = {"failed": True, "reboot_required": True, "failed_update_count": 0, "installed_update_count": 0}
    assert read("win_updates", {}, waiting, False) == {"reboot": True, "count": 0, "errors": 0}
    assert read("win_reboot", {}, {"rebooted": True}, False) == {"reboot": False}
    assert read("stat", {"path": "/var/run/reboot-required"}, {"stat": {"exists": False}}, False) == {"reboot": False}
    assert read("stat", {"path": "/etc/hosts"}, {"stat": {"exists": True}}, False) == {}


@pytest.fixture
def run(project):
    return Run.objects.create(project=project, template_name="Updates", mode="run", status="success")


def _send(run, **data):
    handle_event(run, None, "U", json.dumps(data), {})


def test_store_keeps_what_is_not_reported(run):
    _send(run, host="web-1", patched=True, count=3, reboot=True)
    _send(run, host="web-1", reboot=False)
    p = HostPatch.objects.get()
    assert p.count == 3 and p.reboot is False and p.patched_at and not p.failed
    before = p.patched_at
    _send(run, host="web-1", failed=True)
    p.refresh_from_db()
    assert p.failed and p.patched_at == before
    for bad in ("x", "[]", '{"host": ""}', '{"host": "a", "patched": 1}'):
        patches.store(run, bad)
    assert HostPatch.objects.count() == 1


def test_page_states_and_filter(client, run):
    for name in ("reload", "alt", "never", "reboot"):
        HostResult.objects.create(run=run, project=run.project, host=name, state="ok", mode="run")
    _send(run, host="reload", patched=True, count=0, reboot=False)
    _send(run, host="alt", patched=True)
    _send(run, host="reboot", patched=True, reboot=True)
    HostPatch.objects.filter(host="alt").update(patched_at=timezone.now() - timedelta(days=31))
    client.login(username="owner", password=PW)
    url = reverse("hosts:patches", args=[run.project.slug])
    r = client.get(url)
    assert {x.host: x.state for x in r.context["rows"]} == {
        "reboot": "reboot", "alt": "old", "never": "unknown", "reload": "current"
    }  # fmt: skip
    assert [x.host for x in client.get(url + "?state=old").context["rows"]] == ["alt"]
    assert [x.host for x in client.get(url + "?sort=-update").context["rows"]][-1] == "never"
    assert "Outdated" in client.get(reverse("hosts:detail", args=[run.project.slug]) + "?name=alt").content.decode()


def test_foreign_project_is_hidden(client, run, make_user):
    make_user("foreign")
    client.login(username="foreign", password=PW)
    assert client.get(reverse("hosts:patches", args=[run.project.slug])).status_code == 404
