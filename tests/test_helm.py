"""Checks the Helm chart if helm is installed (skipped otherwise)"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
HELM = os.environ.get("TACHYON_HELM") or shutil.which("helm")

pytestmark = pytest.mark.skipif(not HELM, reason="helm not installed")


@pytest.fixture(scope="module")
def docs():
    out = subprocess.run(
        [
            HELM,
            "template",
            "t",
            str(ROOT / "deploy/helm/tachyon"),
            "-n",
            "tachyon",
            "--set",
            "tls.email=admin@example.com",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def by(docs, kind, name):
    return next(d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name)


def test_runs_namespace_enforces_restricted(docs):
    ns = by(docs, "Namespace", "tachyon-runs")
    assert ns["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "restricted"


def test_runs_network_isolated(docs):
    np = by(docs, "NetworkPolicy", "runs-isolation")
    assert np["spec"]["ingress"] == []
    block = np["spec"]["egress"][1]["to"][0]["ipBlock"]
    assert {"10.42.0.0/16", "10.43.0.0/16", "169.254.0.0/16"} <= set(block["except"])


def test_worker_rbac_minimal(docs):
    role = by(docs, "Role", "tachyon-worker")
    assert role["metadata"]["namespace"] == "tachyon-runs"
    verbs = {v for r in role["rules"] for v in r["verbs"]}
    assert not verbs & {"*", "update", "patch", "escalate", "bind", "impersonate"}
    assert not any("*" in r["resources"] for r in role["rules"])


def test_web_without_token_and_locked_down(docs):
    web = by(docs, "Deployment", "tachyon-web")["spec"]["template"]["spec"]
    assert web["automountServiceAccountToken"] is False
    c = web["containers"][0]
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]


def test_no_secret_values_in_chart(docs):
    assert not any(d["kind"] == "Secret" for d in docs)
    cm = by(docs, "ConfigMap", "tachyon-config")
    assert cm["data"]["TACHYON_ENV"] == "prod"
    assert not any(k in cm["data"] for k in ("DJANGO_SECRET_KEY", "DB_PASSWORD", "TACHYON_ENCRYPTION_KEYS"))


def test_beat_separate_and_worker_scalable(docs):
    beat = by(docs, "Deployment", "tachyon-beat")
    assert beat["spec"]["replicas"] == 1 and beat["spec"]["strategy"]["type"] == "Recreate"
    assert "beat" in beat["spec"]["template"]["spec"]["containers"][0]["command"]
    worker = by(docs, "Deployment", "tachyon-worker")
    assert "--beat" not in worker["spec"]["template"]["spec"]["containers"][0]["command"]
    assert not [d for d in docs if d["kind"] == "PodDisruptionBudget"]


def test_short_tasks_do_not_wait_for_jobs(docs):
    """Two workers, each with its own queue: a long job must not hold up schedules and notifications"""
    jobs = by(docs, "Deployment", "tachyon-worker")["spec"]["template"]
    tasks = by(docs, "Deployment", "tachyon-tasks")["spec"]["template"]
    assert "--queues=celery" in jobs["spec"]["containers"][0]["command"]
    assert "--queues=tasks" in tasks["spec"]["containers"][0]["command"]
    # Ends the pods of lost jobs, and reaches database and queue
    assert tasks["spec"]["serviceAccountName"] == "tachyon-worker"
    assert tasks["metadata"]["labels"] == {
        "app.kubernetes.io/name": "tachyon-tasks",
        "tachyon/db-access": "true",
        "tachyon/redis-access": "true",
    }
    c = tasks["spec"]["containers"][0]["securityContext"]
    assert c["readOnlyRootFilesystem"] is True and c["capabilities"]["drop"] == ["ALL"]


def render(*sets):
    args = [HELM, "template", "t", str(ROOT / "deploy/helm/tachyon"), "-n", "tachyon", "--set", "tls.email=a@b.ch"]
    for s in sets:
        args += ["--set", s]
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def test_daily_backup_is_not_switched_off(docs):
    """The CronJob asks for the setting "Daily backup". If it was false here, no backup ever ran"""
    data = by(docs, "ConfigMap", "tachyon-config")["data"]
    assert data["TACHYON_BACKUP_CRONJOB"] == "true" and "TACHYON_BEAT_BACKUP" not in data
    off = render("postgres.backup.enabled=false")
    assert by(off, "ConfigMap", "tachyon-config")["data"]["TACHYON_BEAT_BACKUP"] == "false"
    assert not [d for d in off if d["kind"] == "CronJob"]


def test_ha_values():
    docs = render("web.replicas=3", "worker.replicas=2", "web.spread=true", "postgres.backup.accessMode=ReadWriteMany")
    assert by(docs, "Deployment", "tachyon-web")["spec"]["replicas"] == 3
    assert by(docs, "PodDisruptionBudget", "tachyon-web")["spec"]["minAvailable"] == 1
    assert by(docs, "PodDisruptionBudget", "tachyon-worker")
    web = by(docs, "Deployment", "tachyon-web")["spec"]["template"]["spec"]
    assert web["affinity"]["podAntiAffinity"]
    assert by(docs, "PersistentVolumeClaim", "tachyon-backups")["spec"]["accessModes"] == ["ReadWriteMany"]


def test_external_postgres():
    docs = render("postgres.external.enabled=true", "postgres.external.host=tachyon-db-rw")
    assert not [d for d in docs if d["kind"] == "StatefulSet"]
    assert not [d for d in docs if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "tachyon-postgres"]
    data = by(docs, "ConfigMap", "tachyon-config")["data"]
    assert data["DB_HOST"] == "tachyon-db-rw" and data["DB_SSLMODE"] == "require"


def test_smtp_and_notify_config(docs):
    data = by(docs, "ConfigMap", "tachyon-config")["data"]
    # Empty means starttls (tachyon/config.py), so it can still be changed in the settings
    assert data["TACHYON_SMTP_SECURITY"] == "" and data["TACHYON_SMTP_HOST"] == ""
    assert data["TACHYON_BASE_URL"].startswith("https://")
    assert "TACHYON_SMTP_PASSWORD" not in data


def test_oidc_off_by_default(docs):
    data = by(docs, "ConfigMap", "tachyon-config")["data"]
    assert "TACHYON_OIDC_ISSUER" not in data and "TACHYON_LDAP_URL" not in data


def test_requirements_cache_pvc(docs):
    pvc = by(docs, "PersistentVolumeClaim", "tachyon-runner-cache")
    assert pvc["metadata"]["namespace"] == "tachyon-runs"
    assert by(docs, "ConfigMap", "tachyon-config")["data"]["TACHYON_RUNNER_CACHE_CLAIM"] == "tachyon-runner-cache"
