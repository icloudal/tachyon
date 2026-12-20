"""Baut die Spezifikation für runner/job.py; hier werden Zugangsdaten entschlüsselt, nur für die Laufzeit"""

from django.conf import settings

from credentials.models import Kind
from inventories.models import Inventory
from systemconfig import runtime


def _inventory_spec(inv) -> dict:
    if inv.kind == Inventory.Kind.STATIC:
        return {"kind": "static", "fmt": inv.fmt, "content": inv.content}
    if inv.kind == Inventory.Kind.PLUGIN:
        from inventories.dynamic import SOURCES, credential_env

        if inv.credential is None:
            raise ValueError(f"Dynamisches Inventory {inv.name}: kein Credential für die Quelle gewählt")
        env, secrets = credential_env(inv.source, inv.credential)
        return {
            "kind": "plugin",
            "plugin": SOURCES[inv.source]["plugin"],
            "filename": SOURCES[inv.source]["filename"],
            "content": inv.content,
            "env": env,
            "secrets": secrets,
        }
    return {"kind": "repo", "path": inv.path}


def _repo_spec(repo) -> dict:
    spec = {"url": repo.url, "branch": repo.branch, "known_hosts": repo.ssh_known_hosts}
    if repo.credential:
        key = "token" if repo.credential.kind == Kind.TOKEN else "ssh_key"
        spec[key] = repo.credential.reveal()
    return spec


def build_adhoc_spec(run) -> dict:
    """Ad-hoc-Befehl: kein Playbook; ein Repository nur, wenn das Inventory dort liegt"""
    from credentials.models import Credential

    a = run.adhoc
    inv = run.inventory
    if inv is None:
        raise ValueError("Inventory des Ad-hoc-Befehls wurde gelöscht")
    creds = Credential.objects.filter(project_id=run.project_id)
    spec = {
        "repo": _repo_spec(inv.repository) if inv.kind == Inventory.Kind.REPO and inv.repository_id else None,
        "inventory": _inventory_spec(inv),
        "known_hosts": inv.ssh_known_hosts,
        "adhoc": {
            "module": a["module"],
            "args": a.get("args", ""),
            "pattern": a.get("pattern") or "all",
            "allowed_modules": runtime.get().adhoc_modules,
        },
        "become": bool(a.get("become")),
        "forks": a.get("forks", 5),
        "verbosity": a.get("verbosity", 0),
        "check": run.mode == "check",
        "timeout": a.get("timeout", 1800),
    }
    if a.get("credential"):
        ssh = creds.get(pk=a["credential"], kind=Kind.SSH_KEY)
        spec["ssh_key"] = ssh.reveal()
        if ssh.username:
            spec["remote_user"] = ssh.username
    if a.get("become_credential"):
        spec["become_password"] = creds.get(pk=a["become_credential"], kind=Kind.PASSWORD).reveal()
    if settings.TACHYON_ENV == "test" and getattr(settings, "TACHYON_GIT_TEST_ALLOW_FILE", False):
        spec["allow_file_repo"] = True
    return spec


def build_spec(run) -> dict:
    if run.adhoc:
        return build_adhoc_spec(run)
    t = run.template
    repo = t.repository
    # Werte des Jobs (Start-Formular, API, Rerun); ältere Jobs ohne diese Felder nutzen das Template
    inv = run.inventory if run.launched and run.inventory_id else t.inventory
    opts = run.options or {}
    environment = t.environment
    if "environment" in opts:
        from environments.models import Environment

        environment = Environment.objects.filter(pk=opts["environment"], project_id=run.project_id).first()
    spec = {
        "repo": {"url": repo.url, "branch": repo.branch, "known_hosts": repo.ssh_known_hosts},
        "inventory": _inventory_spec(inv),
        "known_hosts": inv.ssh_known_hosts,
        # Environment zuerst, das Job-Template überschreibt gleichnamige Variablen
        "extra_vars": {
            **(environment.variables_dict() if environment else {}),
            **t.extra_vars_dict(),
            **(opts.get("extra_vars") or {}),
        },
        "env": environment.env_vars_dict() if environment else {},
        "limit": run.limit if run.launched else t.limit,
        "tags": run.tags if run.launched else t.tags,
        "skip_tags": run.skip_tags if run.launched else t.skip_tags,
        "become": opts.get("become", t.become),
        "become_user": t.become_user,
        "forks": opts.get("forks", t.forks),
        "verbosity": opts.get("verbosity", t.verbosity),
        "diff": opts.get("diff", t.diff),
        "check": run.mode == "check",
        "timeout": opts.get("timeout_seconds", t.timeout_seconds),
        "install_requirements": t.install_requirements,
        "store_facts": t.store_facts,
    }
    # Survey-Antworten zuletzt (gewinnen), als «unsafe»: Ansible wertet kein Jinja darin aus
    survey = {**run.launch_vars, **run.secret_vars()} if run.launched else {}
    if survey:
        spec["unsafe_vars"] = survey
    if t.kind == t.Kind.ROLE:
        spec["role"] = {"path": t.role_path, "tasks": t.role_tasks or "main"}
    else:
        spec["playbook"] = t.playbook
    if repo.credential:
        key = "token" if repo.credential.kind == Kind.TOKEN else "ssh_key"
        spec["repo"][key] = repo.credential.reveal()
    if t.ssh_credential:
        spec["ssh_key"] = t.ssh_credential.reveal()
        if t.ssh_credential.username:
            spec["remote_user"] = t.ssh_credential.username
    if t.vault_credential:
        spec["vault_password"] = t.vault_credential.reveal()
    if t.become_credential:
        spec["become_password"] = t.become_credential.reveal()
    if t.galaxy_credential:
        params = t.galaxy_credential.params or {}
        spec["galaxy"] = {
            "url": params.get("url", ""),
            "auth_url": params.get("auth_url", ""),
            "token": t.galaxy_credential.reveal(),
        }
    if settings.TACHYON_ENV == "test" and getattr(settings, "TACHYON_GIT_TEST_ALLOW_FILE", False):
        spec["allow_file_repo"] = True
    return spec


def requirements_cache_spec(run, directory: str) -> dict | None:
    """Cache-Angaben für den Runner: Ordner des Projekts und die Einträge, denen Tachyon vertraut"""
    from datetime import timedelta

    from django.utils import timezone

    from runs.models import RequirementsCache
    from systemconfig import runtime

    hours = runtime.get().requirements_cache_hours
    if not directory or hours <= 0 or run.adhoc:
        return None
    since = timezone.now() - timedelta(hours=hours)
    trusted = dict(
        RequirementsCache.objects.filter(project_id=run.project_id, created_at__gte=since)
        .order_by("-created_at")
        .values_list("key", "digest")[:50]
    )
    return {
        "dir": f"{directory.rstrip('/')}/project-{run.project_id}",
        "scope": f"project-{run.project_id}",
        "trusted": trusted,
        "max_age": hours * 3600,
    }
