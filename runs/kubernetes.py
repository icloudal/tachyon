"""Running as a Kubernetes job (k3s, AKS, OpenShift)

One job per run in its own namespace with strict security settings. The specification including secrets is in a
secret that is mounted as a read-only volume (stored in RAM) and deleted with the job. Network rules (no access to
database, Redis, Kubernetes API) come with the Helm chart"""

import json
import re
import threading
import time

from django.conf import settings
from django.db import DatabaseError, connection
from django.utils.translation import gettext

from runs.executors import Heartbeat, LineSink, handle_event
from runs.models import Run
from runs.spec import build_spec, requirements_cache_spec
from systemconfig import runtime

SPEC_DIR = "/run/tachyon"
LABEL = "tachyon.run/id"
CACHE_DIR = "/cache"  # PVC for the requirements.yml cache, only if TACHYON_RUNNER_CACHE_CLAIM is set
# Timestamp that Kubernetes puts in front of every log line (timestamps=True), without the "Z"
LOG_TIMESTAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z ")
MAX_RECONNECTS = 60
POD_TMP = "/scratch"  # own emptyDir in memory as TMPDIR


def _name(run: Run) -> str:
    return f"tachyon-run-{run.pk}"


def secret_manifest(run: Run, spec: dict) -> dict:
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": _name(run), "labels": {"app.kubernetes.io/name": "tachyon-run", LABEL: str(run.pk)}},
        "type": "Opaque",
        "stringData": {"spec.json": json.dumps(spec)},
    }


def job_manifest(run: Run, timeout: int) -> dict:
    s = settings
    profile = run.project.runner_profile
    labels = {
        "app.kubernetes.io/name": "tachyon-run",
        LABEL: str(run.pk),
        # For own NetworkPolicies per project or runner profile
        "tachyon/project": run.project.slug[:63],
        **({"tachyon/runner-profile": profile.slug} if profile else {}),
    }
    manifest = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": _name(run), "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": timeout + 120,
            "ttlSecondsAfterFinished": 600,
            "template": {
                "metadata": {"labels": labels},
                "spec": {
                    "restartPolicy": "Never",
                    "automountServiceAccountToken": False,
                    "enableServiceLinks": False,
                    "serviceAccountName": getattr(s, "TACHYON_RUNNER_SERVICE_ACCOUNT", "tachyon-runner"),
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 10001,
                        "runAsGroup": 10001,
                        "fsGroup": 10001,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [
                        {
                            "name": "runner",
                            "image": s.TACHYON_RUNNER_IMAGE,
                            "imagePullPolicy": "IfNotPresent",
                            "command": ["python", "-m", "runner.job", "--spec-file", f"{SPEC_DIR}/spec.json"],
                            "env": [{"name": "HOME", "value": "/work"}, {"name": "TMPDIR", "value": POD_TMP}],
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "privileged": False,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "resources": {
                                "requests": {"cpu": "250m", "memory": "256Mi", "ephemeral-storage": "256Mi"},
                                "limits": {
                                    "cpu": runtime.get().run_cpu_limit,
                                    "memory": runtime.get().run_memory_limit,
                                    "ephemeral-storage": "2Gi",
                                },
                            },
                            "volumeMounts": [
                                {"name": "spec", "mountPath": SPEC_DIR, "readOnly": True},
                                {"name": "work", "mountPath": "/work"},
                                {"name": "tmp", "mountPath": POD_TMP},
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": "spec", "secret": {"secretName": _name(run), "defaultMode": 0o400}},
                        {"name": "work", "emptyDir": {"sizeLimit": "2Gi"}},
                        {"name": "tmp", "emptyDir": {"medium": "Memory", "sizeLimit": "256Mi"}},
                    ],
                },
            },
        },
    }
    if profile:
        from projects import runner as runner_profiles

        runner_profiles.apply(manifest["spec"]["template"]["spec"], profile)
    claim = getattr(s, "TACHYON_RUNNER_CACHE_CLAIM", "")
    if claim:
        pod = manifest["spec"]["template"]["spec"]
        # Only the folder of the own project, not the whole cache of all projects
        sub = f"project-{run.project_id}"
        pod["containers"][0]["volumeMounts"].append(
            {"name": "cache", "mountPath": f"{CACHE_DIR}/{sub}", "subPath": sub}
        )
        pod["volumes"].append({"name": "cache", "persistentVolumeClaim": {"claimName": claim}})
    return manifest


class KubernetesExecutor:
    def __init__(self, core=None, batch=None):
        if core is None or batch is None:
            from kubernetes import client, config

            try:
                config.load_incluster_config()
            except config.ConfigException:
                config.load_kube_config()
            core, batch = client.CoreV1Api(), client.BatchV1Api()
        self.core, self.batch = core, batch
        self.ns = settings.TACHYON_RUN_NAMESPACE

    def _pod_name(self, run: Run, wait_seconds: int = 300) -> str | None:
        from kubernetes import watch

        w = watch.Watch()
        for event in w.stream(
            self.core.list_namespaced_pod, self.ns, label_selector=f"{LABEL}={run.pk}", timeout_seconds=wait_seconds
        ):
            pod = event["object"]
            if pod.status.phase in ("Running", "Succeeded", "Failed"):
                w.stop()
                return pod.metadata.name
        return None

    def _watch_cancel(self, run: Run, stop: threading.Event, state: dict) -> None:
        heartbeat = Heartbeat(run)
        while not stop.wait(1.0):
            try:
                heartbeat.beat()
                cancel = Run.objects.filter(pk=run.pk, cancel_requested=True).exists()
            except DatabaseError:
                # Database restarted: connect again, otherwise the running job would count as lost without a heartbeat
                connection.close()
                continue
            if cancel:
                state["canceled"] = True
                self.delete(run)
                return

    def delete(self, run: Run) -> None:
        for fn in (
            lambda: self.batch.delete_namespaced_job(_name(run), self.ns, propagation_policy="Foreground"),
            lambda: self.core.delete_namespaced_secret(_name(run), self.ns),
        ):
            try:
                fn()
            except Exception:  # noqa: BLE001, S110 (already deleted is fine)
                pass

    def _follow(self, run: Run, pod: str, sink: LineSink, state: dict) -> None:
        """Follow the output. If the connection breaks (API server restarted, long jobs) while the pod is still
        running, it connects again; the timestamp of every line prevents duplicate output"""
        last = ""
        for attempt in range(MAX_RECONNECTS):
            if attempt:
                time.sleep(min(attempt, 10))
            try:
                stream = self.core.read_namespaced_pod_log(
                    pod, self.ns, follow=True, timestamps=True, _preload_content=False
                )
                buf = b""
                for chunk in stream.stream():
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        line = raw.decode("utf-8", "replace")
                        if m := LOG_TIMESTAMP.match(line):
                            # Kubernetes leaves out trailing zeros ("…:02Z"): bring them to the same length,
                            # otherwise the comparison is wrong
                            stamp = (m.group(1) if "." in m.group(1) else m.group(1) + ".").ljust(30, "0")
                            if stamp <= last:
                                continue
                            last, line = stamp, line[m.end() :]
                        kind, _, text = line.partition("|")
                        handle_event(run, sink, kind, text, state)
            except Exception:  # noqa: BLE001 (connection dropped: decide below whether to connect again)
                if state.get("canceled"):
                    return
            if "exit" in state or state.get("canceled") or not self._pod_running(pod):
                return

    def _pod_running(self, pod: str) -> bool:
        try:
            return self.core.read_namespaced_pod(pod, self.ns).status.phase == "Running"
        except Exception:  # noqa: BLE001 (pod deleted or API unreachable)
            return False

    def execute(self, run: Run) -> dict:
        spec = build_spec(run)
        spec["workdir"] = "/work"
        if getattr(settings, "TACHYON_RUNNER_CACHE_CLAIM", ""):
            if cache := requirements_cache_spec(run, CACHE_DIR):
                spec["requirements_cache"] = cache
        timeout = int(spec.get("timeout", 3600))
        job = self.batch.create_namespaced_job(self.ns, job_manifest(run, timeout))
        secret = secret_manifest(run, spec)
        secret["metadata"]["ownerReferences"] = [
            {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "name": job.metadata.name,
                "uid": job.metadata.uid,
                "blockOwnerDeletion": False,
            }
        ]
        self.core.create_namespaced_secret(self.ns, secret)
        del spec, secret
        state: dict = {}
        stop = threading.Event()
        watcher = threading.Thread(target=self._watch_cancel, args=(run, stop, state), daemon=True)
        watcher.start()
        sink = LineSink(run)
        try:
            pod = self._pod_name(run)
            if pod is None:
                state["error"] = gettext("The job pod did not start (check image, resources or policies)")
                return state
            self._follow(run, pod, sink, state)
        finally:
            stop.set()
            sink.close()
            self.delete(run)
        from runs.executors import stray_error

        stray_error(state, None)
        return state
