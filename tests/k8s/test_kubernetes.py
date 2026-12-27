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
    s = secret_manifest(run, {"vault_password": "secret"})
    assert json.loads(s["stringData"]["spec.json"]) == {"vault_password": "secret"}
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

    def read_namespaced_pod_log(self, name, ns, follow, timestamps, _preload_content):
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


def test_heartbeat_survives_a_database_restart(run, monkeypatch):
    """Without a heartbeat the running job counts as lost, and its pod is deleted"""
    from django.db import OperationalError

    from runs import kubernetes

    beats, closed = [], []

    class Flaky:
        def __init__(self, run):
            pass

        def beat(self):
            beats.append(1)
            if len(beats) == 1:
                raise OperationalError("server closed the connection")

    monkeypatch.setattr(kubernetes, "Heartbeat", Flaky)
    monkeypatch.setattr(kubernetes, "connection", SimpleNamespace(close=lambda: closed.append(1)))
    stop = SimpleNamespace(wait=lambda seconds: len(beats) >= 3)
    state = {}
    KubernetesExecutor(FakeCore([]), FakeBatch())._watch_cancel(run, stop, state)
    assert len(beats) == 3 and closed == [1] and "canceled" not in state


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
    sub = f"project-{run.project_id}"
    assert {"name": "cache", "mountPath": f"/cache/{sub}", "subPath": sub} in pod["containers"][0]["volumeMounts"]


def test_cache_spec_and_digest(run, settings):
    from runs.executors import handle_event
    from runs.models import RequirementsCache
    from runs.spec import requirements_cache_spec

    key, digest = "a" * 64, "b" * 64
    state = {}
    handle_event(run, None, "Q", f"{key} {digest}", state)
    handle_event(run, None, "Q", "broken ../x", state)
    assert RequirementsCache.objects.count() == 0  # only saved at "P" (playbook starts)
    handle_event(run, None, "P", "", state)
    # After the start, playbook code can write lines of its own: they are discarded
    handle_event(run, None, "Q", f"{'c' * 64} {digest}", state)
    handle_event(run, None, "C", "f" * 40, state)
    assert RequirementsCache.objects.count() == 1
    cache = requirements_cache_spec(run, "/cache")
    assert cache["dir"] == f"/cache/project-{run.project_id}"
    assert cache["trusted"] == {key: digest}
    settings.TACHYON_REQUIREMENTS_CACHE_HOURS = 0
    assert requirements_cache_spec(run, "/cache") is None
    assert requirements_cache_spec(run, "") is None


def test_cache_digest_without_start_marker_is_dropped(run):
    from runs.executors import handle_event
    from runs.models import RequirementsCache

    handle_event(run, None, "Q", f"{'a' * 64} {'b' * 64}", {})
    assert not RequirementsCache.objects.exists()


class DroppingCore(FakeCore):
    """Protocol whose connection breaks once in the middle of the output; afterwards everything comes from the
    beginning"""

    LINES = [
        b"2026-12-22T09:00:01.1Z L|one\n",
        b"2026-12-22T09:00:01.123456789Z L|two\n",
        b"2026-12-22T09:00:02Z L|three\n",
        b"2026-12-22T09:00:02.5Z X|0\n",
    ]

    def __init__(self, phase="Running"):
        super().__init__([])
        self.phase, self.calls = phase, 0

    def read_namespaced_pod_log(self, name, ns, follow, timestamps, _preload_content):
        assert timestamps
        self.calls += 1
        if self.calls == 1:

            def broken():
                yield from self.LINES[:2]
                raise ConnectionError("API server restarted")

            return SimpleNamespace(stream=broken)
        return FakeStream(self.LINES)

    def read_namespaced_pod(self, name, ns):
        return SimpleNamespace(status=SimpleNamespace(phase=self.phase))


class Collect:
    def __init__(self):
        self.lines = []

    def add(self, text):
        self.lines.append(text)


@pytest.mark.parametrize(("phase", "lines", "exit_code"), [("Running", 3, 0), ("Failed", 2, None)])
def test_log_reconnects_without_duplicates(monkeypatch, phase, lines, exit_code):
    from runs.kubernetes import KubernetesExecutor

    monkeypatch.setattr("runs.kubernetes.time.sleep", lambda s: None)
    executor = KubernetesExecutor(core=DroppingCore(phase), batch=FakeBatch())
    sink, state = Collect(), {}
    executor._follow(SimpleNamespace(pk=1), "pod", sink, state)
    assert sink.lines == ["one", "two", "three"][:lines] and state.get("exit") == exit_code
