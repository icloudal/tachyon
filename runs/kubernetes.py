"""Ausführung als Kubernetes-Job (k3s, AKS, OpenShift)

Je Lauf ein Job im eigenen Namespace mit strengen Sicherheitsvorgaben. Die Spezifikation inklusive Geheimnissen
liegt in einem Secret, das als schreibgeschütztes Volume (Speicher im RAM) eingebunden und mit dem Job gelöscht
wird. Netzwerkregeln (kein Zugriff auf Datenbank, Redis, Kubernetes-API) liefert das Helm-Chart
"""

import json
import threading

from django.conf import settings

from runs.executors import LineSink, handle_event
from runs.models import Run
from runs.spec import build_spec, requirements_cache_spec
from systemconfig import runtime

SPEC_DIR = "/run/tachyon"
LABEL = "tachyon.run/id"
CACHE_DIR = "/cache"  # PVC für den requirements.yml-Cache, nur wenn TACHYON_RUNNER_CACHE_CLAIM gesetzt
POD_TMP = "/scratch"  # eigenes emptyDir im Arbeitsspeicher als TMPDIR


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
    labels = {"app.kubernetes.io/name": "tachyon-run", LABEL: str(run.pk)}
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
    claim = getattr(s, "TACHYON_RUNNER_CACHE_CLAIM", "")
    if claim:
        pod = manifest["spec"]["template"]["spec"]
        pod["containers"][0]["volumeMounts"].append({"name": "cache", "mountPath": CACHE_DIR})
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
        while not stop.wait(1.0):
            if Run.objects.filter(pk=run.pk, cancel_requested=True).exists():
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
            except Exception:  # noqa: BLE001, S110 (schon gelöscht ist in Ordnung)
                pass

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
                state["error"] = "Der Lauf-Pod ist nicht gestartet (Image, Ressourcen oder Richtlinien prüfen)"
                return state
            stream = self.core.read_namespaced_pod_log(pod, self.ns, follow=True, _preload_content=False)
            buf = b""
            for chunk in stream.stream():
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    kind, _, text = raw.decode("utf-8", "replace").partition("|")
                    handle_event(run, sink, kind, text, state)
        finally:
            stop.set()
            sink.flush()
            self.delete(run)
        return state
