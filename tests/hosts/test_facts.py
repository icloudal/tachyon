import json

import pytest
from django.urls import reverse

from hosts.models import HostFacts, store_facts
from runs.models import Run

from .conftest import PW

FACTS = {
    "ansible_distribution": "Debian",
    "ansible_distribution_version": "13",
    "ansible_kernel": "6.12",
    "ansible_default_ipv4": {"address": "10.0.0.5"},
    "ansible_memtotal_mb": 2048,
    "ansible_processor_vcpus": 2,
}


@pytest.fixture
def run(project):
    return Run.objects.create(project=project, template_name="T", mode="run", status="success")


def test_store_and_update(run):
    store_facts(run, json.dumps({"host": "web-01", "facts": FACTS}))
    store_facts(run, json.dumps({"host": "web-01", "facts": {**FACTS, "ansible_kernel": "6.13"}}))
    store_facts(run, "kein json")
    store_facts(run, json.dumps({"host": "", "facts": {}}))
    store_facts(run, json.dumps({"host": "x", "facts": []}))
    f = HostFacts.objects.get()
    assert f.get("kernel") == "6.13" and f.run_id == run.pk
    summary = dict(f.summary())
    assert (
        summary["System"] == "Debian 13" and summary["IPv4"] == "10.0.0.5" and summary["Arbeitsspeicher"] == "2048 MB"
    )


def test_handle_event_stores_facts(run):
    from runs.executors import handle_event

    handle_event(run, None, "F", json.dumps({"host": "db-01", "facts": FACTS}), {})
    assert HostFacts.objects.filter(host="db-01").exists()


def test_detail_shows_facts_escaped(client, run):
    client.login(username="owner", password=PW)
    store_facts(run, json.dumps({"host": "web-01", "facts": {**FACTS, "evil": "<script>x</script>"}}))
    html = client.get(reverse("hosts:detail", args=[run.project.slug]) + "?name=web-01").content.decode()
    assert "Debian 13" in html and "10.0.0.5" in html
    assert "<script>x</script>" not in html and "&lt;script&gt;" in html


def test_spec_passes_store_facts(run):
    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository
    from runs.spec import build_spec

    repo = Repository.objects.create(project=run.project, name="r", url="https://gitlab.example.com/a.git")
    inv = Inventory.objects.create(project=run.project, name="i", kind="static", fmt="ini", content="x\n")
    t = Template.objects.create(
        project=run.project, name="T", repository=repo, playbook="site.yml", inventory=inv, store_facts=True
    )
    run.template = t
    assert build_spec(run)["store_facts"] is True
