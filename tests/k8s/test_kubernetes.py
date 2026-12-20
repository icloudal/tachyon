import json
from types import SimpleNamespace

import pytest

from inventories.models import Inventory
from playbooks.models import Template
from repos.models import Repository
from runs.kubernetes import KubernetesExecutor, job_manifest, secret_manifest
from runs.models import Run


@pytest.fixture
def run(project):
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="[w]\nx\n")
    t = Template.objects.create(project=project, name="T", repository=repo, playbook="site.yml", inventory=inv)
    return Run.objects.create(project=project, template=t, template_name="T", mode="run")


def test_job_is_locked_down(run, settings):
    settings.TACHYON_RUNNER_IMAGE = "registry.example.com/tachyon-runner:0.1.0"
    job = job_manifest(run, 3600)
    pod = job["spec"]["template"]["spec"]
    c = pod["containers"][0]
    assert job["spec"]["backoffLimit"] == 0
    assert job["spec"]["activeDeadlineSeconds"] == 3720
    assert pod["automountServiceAccountToken"] is False
    assert pod["enableServiceLinks"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
    assert c["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "privileged": False,
        "capabilities": {"drop": ["ALL"]},
    }
    assert c["resources"]["limits"]["memory"] and c["resources"]["limits"]["cpu"]
    assert "env" not in json.dumps(c["env"]).lower() or all(e["name"] in ("HOME", "TMPDIR") for e in c["env"])
    assert c["command"][-2:] == ["--spec-file", "/run/tachyon/spec.json"]
    spec_vol = next(v for v in pod["volumes"] if v["name"] == "spec")
    assert spec_vol["secret"]["defaultMode"] == 0o400
    assert not any("hostPath" in v for v in pod["volumes"])
    assert c["image"] == "registry.example.com/tachyon-runner:0.1.0"


def test_secret_carries_spec(run):
    s = secret_manifest(run, {"vault_password": "geheim"})
    assert json.loads(s["stringData"]["spec.json"]) == {"vault_password": "geheim"}
    assert s["metadata"]["name"] == f"tachyon-run-{run.pk}"


class FakeStream:
    def __init__(self, data):
        self.data = data

    def stream(self):
        yield from self.data


class FakeCore:
    def __init__(self, log):
        self.log = log
        self.created, self.deleted = [], []

    def create_namespaced_secret(self, ns, body):
        self.created.append(body)

    def delete_namespaced_secret(self, name, ns):
        self.deleted.append(("secret", name))

    def read_namespaced_pod_log(self, name, ns, follow, _preload_content):
        return FakeStream(self.log)


class FakeBatch:
    def __init__(self):
        self.created, self.deleted = [], []

    def create_namespaced_job(self, ns, body):
        self.created.append(body)
        return SimpleNamespace(metadata=SimpleNamespace(name=body["metadata"]["name"], uid="uid-1"))

    def delete_namespaced_job(self, name, ns, propagation_policy):
        self.deleted.append(("job", name))


@pytest.mark.django_db(transaction=True)
def test_execute_streams_and_cleans_up(run, monkeypatch):
    log = [
        b"C|abc\nL|PLAY [x]\nL|ok: [w",
        b'eb-01]\nS|{"web-01": {"ok": 1, "changed": 0, "failed": 0, ',
        b'"unreachable": 0}}\nX|0\n',
    ]
    core, batch = FakeCore(log), FakeBatch()
    ex = KubernetesExecutor(core=core, batch=batch)
    monkeypatch.setattr(ex, "_pod_name", lambda r: "pod-1")
    state = ex.execute(run)
    assert state["exit"] == 0 and state["stats"]["web-01"]["ok"] == 1
    run.refresh_from_db()
    assert run.commit == "abc"
    assert list(run.lines.values_list("text", flat=True)) == ["PLAY [x]", "ok: [web-01]"]
    assert core.created[0]["metadata"]["ownerReferences"][0]["uid"] == "uid-1"
    assert ("job", f"tachyon-run-{run.pk}") in batch.deleted


def test_prod_uses_redis_cache():
    from tachyon.config import load
    from tests.test_settings import PROD

    s = load(PROD)
    assert s["CACHES"]["default"]["BACKEND"] == "django.core.cache.backends.redis.RedisCache"


def test_cache_volume_only_with_claim(run, settings):
    settings.TACHYON_RUNNER_CACHE_CLAIM = ""
    pod = job_manifest(run, 3600)["spec"]["template"]["spec"]
    assert all(v["name"] != "cache" for v in pod["volumes"])
    settings.TACHYON_RUNNER_CACHE_CLAIM = "tachyon-runner-cache"
    pod = job_manifest(run, 3600)["spec"]["template"]["spec"]
    assert {"name": "cache", "persistentVolumeClaim": {"claimName": "tachyon-runner-cache"}} in pod["volumes"]
    assert {"name": "cache", "mountPath": "/cache"} in pod["containers"][0]["volumeMounts"]


def test_cache_spec_and_digest(run, settings):
    from runs.executors import handle_event
    from runs.models import RequirementsCache
    from runs.spec import requirements_cache_spec

    key, digest = "a" * 64, "b" * 64
    handle_event(run, None, "Q", f"{key} {digest}", {})
    handle_event(run, None, "Q", "kaputt ../x", {})
    assert RequirementsCache.objects.count() == 1
    cache = requirements_cache_spec(run, "/cache")
    assert cache["dir"] == f"/cache/project-{run.project_id}"
    assert cache["trusted"] == {key: digest}
    settings.TACHYON_REQUIREMENTS_CACHE_HOURS = 0
    assert requirements_cache_spec(run, "/cache") is None
    assert requirements_cache_spec(run, "") is None
