"""Runner-Profile: Knoten und Grenzen pro Projekt"""

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.urls import reverse

from projects import runner
from projects.models import RunnerProfile
from runs.kubernetes import job_manifest

from .test_kubernetes import run  # noqa: F401

PW = "Sehr-sicheres-Passwort-42"


def pod(r):  # noqa: F811
    return job_manifest(r, 3600)["spec"]["template"]["spec"]


def test_labels_without_profile(run):  # noqa: F811
    m = job_manifest(run, 3600)
    labels = m["spec"]["template"]["metadata"]["labels"]
    assert labels["tachyon/project"] == run.project.slug and "tachyon/runner-profile" not in labels
    assert "nodeSelector" not in pod(run) and "tolerations" not in pod(run)


def test_profile_applied(run):  # noqa: F811
    p = RunnerProfile.objects.create(
        name="DMZ",
        slug="dmz",
        node_selector={"tachyon/zone": "dmz"},
        tolerations=[{"key": "dmz", "operator": "Exists", "effect": "NoSchedule"}],
        cpu_limit="2",
        memory_limit="2Gi",
    )
    run.project.runner_profile = p
    run.project.save()
    spec = pod(run)
    assert spec["nodeSelector"] == {"tachyon/zone": "dmz"}
    assert spec["tolerations"][0]["key"] == "dmz"
    assert spec["containers"][0]["resources"]["limits"]["cpu"] == "2"
    assert spec["containers"][0]["resources"]["limits"]["memory"] == "2Gi"
    assert job_manifest(run, 3600)["spec"]["template"]["metadata"]["labels"]["tachyon/runner-profile"] == "dmz"


@pytest.mark.parametrize("text", ["- a", "bad key!: x", "zone: 'wert mit leerzeichen'"])
def test_bad_node_selector(text):
    with pytest.raises(ValidationError):
        runner.parse_node_selector(text)


@pytest.mark.parametrize(
    "text",
    [
        "zone: x",
        "- key: a\n  operator: Gleich",
        "- key: a\n  effect: Never",
        "- key: a\n  operator: Exists\n  value: b",
        "- foo: 1",
    ],
)
def test_bad_tolerations(text):
    with pytest.raises(ValidationError):
        runner.parse_tolerations(text)


def test_admin_page_assigns_projects(client, run):  # noqa: F811
    get_user_model().objects.create_user(username="root", password=PW, is_superuser=True, is_staff=True)
    client.login(username="root", password=PW)
    r = client.post(
        reverse("runnerprofiles:create"),
        {
            "name": "DMZ",
            "slug": "dmz",
            "node_selector_yaml": "tachyon/zone: dmz",
            "tolerations_yaml": "- key: dmz\n  operator: Exists\n  effect: NoSchedule",
            "cpu_limit": "500m",
            "memory_limit": "1Gi",
            "projects": [run.project.pk],
        },
    )
    assert r.status_code == 302, r.context["form"].errors
    run.project.refresh_from_db()
    assert run.project.runner_profile.slug == "dmz"
    assert "DMZ" in client.get(reverse("runnerprofiles:list")).content.decode()


def test_admin_only(client, run):  # noqa: F811
    get_user_model().objects.create_user(username="nobody", password=PW)
    client.login(username="nobody", password=PW)
    assert client.get(reverse("runnerprofiles:list")).status_code == 403
