"""Zähler «Hosts»: was heute in den Inventories steht, nicht was je einen Job hatte"""

import pytest
from django.urls import reverse
from django.utils import timezone

from hosts.models import HostResult
from inventories import known
from inventories.models import Inventory
from projects.overview import cards
from repos.git import GitError
from repos.models import Repository
from runs.models import Run

from .conftest import PW


@pytest.fixture(autouse=True)
def no_worker(monkeypatch):
    asked = []
    monkeypatch.setattr("inventories.tasks.refresh_hosts.delay", lambda: asked.append(1))
    return asked


def result(project, host, inv=None):
    run = Run.objects.create(project=project, template_name="t", inventory=inv, status="success")
    HostResult.objects.create(run=run, project=project, host=host, state="ok", mode="run", finished_at=timezone.now())


def count(project):
    return cards(type(project).objects.filter(pk=project.pk))[0]["hosts"]


def test_only_hosts_of_the_inventories_count(client, project):
    Inventory.objects.create(project=project, name="a", host_names=["db-1", "web-1"])
    Inventory.objects.create(project=project, name="b", host_names=["web-1", "web-2"])
    result(project, "web-1")
    result(project, "alt-1")
    assert count(project) == 3
    client.login(username=project.created_by.username, password=PW)
    html = client.get(reverse("hosts:list", args=[project.slug])).content.decode()
    assert "3 Hosts in den Inventories" in html and "2 noch ohne Job" in html
    assert html.count("Nicht im Inventory") == 1
    # Ein dynamisches Inventory könnte ihn noch enthalten: dann keine Behauptung
    Inventory.objects.create(project=project, name="pve", kind="plugin", source="proxmox")
    html = client.get(reverse("hosts:list", args=[project.slug])).content.decode()
    assert "Nicht im Inventory" not in html


def test_dynamic_counts_hosts_with_recent_jobs(project, no_worker):
    inv = Inventory.objects.create(project=project, name="pve", kind="plugin", source="proxmox")
    result(project, "vm-1", inv)
    result(project, "alt-1")
    assert count(project) == 1 and not no_worker


def test_saved_before_the_update_is_read_once(project):
    Inventory.objects.create(project=project, name="alt", content="[web]\nweb-1\nweb-2\n")
    assert known.refresh() == 1 and known.refresh() == 0
    assert count(project) == 2


def test_repository_is_read_by_the_task(project, monkeypatch, no_worker):
    from django.core.cache import cache

    cache.clear()
    repo = Repository.objects.create(project=project, name="r", url="https://git.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="r", kind="repo", repository=repo, path="inv/prod.yml")
    assert count(project) == 0 and no_worker  # noch nie gelesen: der Task wird angestossen
    text = "all:\n  children:\n    linux:\n      hosts:\n        a-1:\n        a-2:\n"
    monkeypatch.setattr("repos.views._snapshot", lambda r, refresh: {"texts": {"inv/prod.yml": text}})
    assert known.refresh() == 1 and known.refresh() == 0
    assert count(project) == 2

    def broken(r, refresh):
        raise GitError("weg")

    monkeypatch.setattr("repos.views._snapshot", broken)
    known.refresh()
    inv.refresh_from_db()
    assert inv.host_names == ["a-1", "a-2"]  # nicht erreichbar: der letzte Stand bleibt
