"""Builds the specification for runner/job.py; credentials are decrypted here, only for the time of the run"""

from django.conf import settings
from django.utils.translation import gettext as _

from credentials.models import Kind
from inventories.models import Inventory
from systemconfig import runtime


def _inventory_spec(inv) -> dict:
    if inv.kind == Inventory.Kind.STATIC:
        return {"kind": "static", "fmt": inv.fmt, "content": inv.content}
    if inv.kind == Inventory.Kind.PLUGIN:
        from inventories.dynamic import SOURCES, credential_env

        if inv.credential is None:
            raise ValueError(_("Dynamic inventory %(name)s: no credential chosen for the source") % {"name": inv.name})
        env, secrets = credential_env(inv.source, inv.credential)
        return {
            "kind": "plugin",
            "plugin": SOURCES[inv.source]["plugin"],
            "filename": SOURCES[inv.source]["filename"],
            "content": inv.content,
            "env": env,
            "secrets": secrets,
        }
    if inv.kind == Inventory.Kind.COMBINED:
        parts = [_inventory_spec(src) for src in inv.sources.order_by("name") if src.kind != Inventory.Kind.COMBINED]
        return {"kind": "combined", "parts": parts, "pattern": inv.pattern}
    return {"kind": "repo", "path": inv.path}


def known_hosts_of(inv) -> str:
    """Combined: own host keys plus those of all sources"""
    if inv.kind != Inventory.Kind.COMBINED:
        return inv.ssh_known_hosts
    parts = [inv.ssh_known_hosts, *(src.ssh_known_hosts for src in inv.sources.order_by("name"))]
    return "\n".join(p.strip() for p in parts if p and p.strip())


def _repo_spec(repo) -> dict:
    spec = {"url": repo.url, "branch": repo.branch, "known_hosts": repo.ssh_known_hosts}
    spec.update(submodules=repo.submodules, lfs=repo.lfs)
    if repo.credential:
        key = "token" if repo.credential.kind == Kind.TOKEN else "ssh_key"
        spec[key] = repo.credential.reveal()
    return spec


def build_adhoc_spec(run) -> dict:
    """Ad hoc command: no playbook; a repository only if the inventory is there"""
    from credentials.models import Credential

    a = run.adhoc
    if a.get("lint"):
        return build_lint_spec(run)
    inv = run.inventory
    if inv is None:
        raise ValueError(_("The inventory of the ad hoc command was deleted"))
    creds = Credential.objects.filter(project_id=run.project_id)
    spec = {
        "repo": _repo_spec(inv.repository) if inv.kind == Inventory.Kind.REPO and inv.repository_id else None,
        "inventory": _inventory_spec(inv),
        "known_hosts": known_hosts_of(inv),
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
    if a.get("login_credential"):
        _custom_credentials(creds.filter(pk=a["login_credential"]), spec)
        if "credential_vars" not in spec:
            raise ValueError(_("The credential for signing in was deleted"))
    if settings.TACHYON_ENV == "test" and getattr(settings, "TACHYON_GIT_TEST_ALLOW_FILE", False):
        spec["allow_file_repo"] = True
    return spec


def build_lint_spec(run) -> dict:
    """ansible-lint: only the repository, no hosts and no other credentials"""
    from repos.models import Repository
    from runs.lint import TIMEOUT

    repo = Repository.objects.filter(pk=run.adhoc["lint"], project_id=run.project_id).first()
    if repo is None:
        raise ValueError(_("The repository was deleted"))
    spec = {"repo": _repo_spec(repo), "lint": True, "inventory": {"kind": "static", "content": ""}, "timeout": TIMEOUT}
    if settings.TACHYON_ENV == "test" and getattr(settings, "TACHYON_GIT_TEST_ALLOW_FILE", False):
        spec["allow_file_repo"] = True
    return spec


def run_language(run) -> str:
    """Language of the messages of a job: that of the user who started it, else the default language"""
    from django.conf import settings

    lang = getattr(run.created_by, "language", "") if run.created_by_id else ""
    return lang or settings.FALLBACK_LANGUAGE


def build_spec(run) -> dict:
    spec = _build_spec(run)
    spec["lang"] = run_language(run)
    return spec


def _build_spec(run) -> dict:
    if run.adhoc:
        return build_adhoc_spec(run)
    t = run.template
    repo = t.repository
    # Values of the job (start form, API, rerun); older jobs without these fields use the template
    inv = run.inventory if run.launched and run.inventory_id else t.inventory
    opts = run.options or {}
    environment = t.environment
    if opts.get("check_run") and t.updated_at > run.created_at:
        raise ValueError(_("The template was changed after the start; please apply after a new check mode run"))
    if "environment" in opts:
        from environments.models import Environment

        environment = Environment.objects.filter(pk=opts["environment"], project_id=run.project_id).first()
    spec = {
        "repo": _repo_spec(repo),
        "inventory": _inventory_spec(inv),
        "known_hosts": known_hosts_of(inv),
        # Environment first, the job template overrides variables with the same name
        "extra_vars": {
            **(environment.variables_dict() if environment else {}),
            **t.extra_vars_dict(),
            # ansible_* at the start only comes from editors (survey.resolve), as a normal variable
            **{k: v for k, v in (opts.get("extra_vars") or {}).items() if str(k).lower().startswith("ansible_")},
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
    # Survey answers last (they win), as "unsafe": Ansible evaluates no Jinja in them. Start variables are "unsafe"
    # too: data, no Jinja (otherwise code on the runner, e.g. lookup('pipe'))
    launch_extra = {
        k: v for k, v in (opts.get("extra_vars") or {}).items() if not str(k).lower().startswith("ansible_")
    }
    survey = {**launch_extra, **run.launch_vars, **run.secret_vars()} if run.launched else dict(launch_extra)
    spec["secrets"] = [str(v) for v in run.secret_vars().values() if v not in (None, "")] if run.launched else []
    if survey:
        spec["unsafe_vars"] = survey
    if opts.get("check_commit"):
        spec["repo"]["expect_commit"] = opts["check_commit"]
    if t.kind == t.Kind.ROLE:
        spec["role"] = {"path": t.role_path, "tasks": t.role_tasks or "main"}
    else:
        spec["playbook"] = t.playbook
    if t.ssh_credential:
        spec["ssh_key"] = t.ssh_credential.reveal()
        if t.ssh_credential.username:
            spec["remote_user"] = t.ssh_credential.username
        extra = t.extra_ssh_credentials.filter(kind=Kind.SSH_KEY).exclude(pk=t.ssh_credential_id).order_by("name")
        spec["ssh_keys_extra"] = [c.reveal() for c in extra]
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
    _custom_credentials(t.extra_credentials, spec)
    if settings.TACHYON_ENV == "test" and getattr(settings, "TACHYON_GIT_TEST_ALLOW_FILE", False):
        spec["allow_file_repo"] = True
    return spec


def _custom_credentials(chosen, spec) -> None:
    """Values of the credentials of custom types: environment variables, variables (as unsafe, without Jinja),
    masking"""
    from credentials import custom

    for cred in chosen.filter(kind=Kind.CUSTOM).select_related("credential_type").order_by("name"):
        env, extra, secrets = custom.inject(cred.credential_type, cred.custom_values())
        spec["env"] = {**spec.get("env", {}), **env}
        # Own file before the survey answers (an answer can deliberately override it); ansible_* is allowed here,
        # e.g. ansible_user, because only editors create credential types
        spec["credential_vars"] = {**spec.get("credential_vars", {}), **extra}
        spec["secrets"] = [*spec.get("secrets", []), *secrets]


def requirements_cache_spec(run, directory: str) -> dict | None:
    """Cache details for the runner: folder of the project and the entries that Tachyon trusts"""
    from datetime import timedelta

    from django.utils import timezone

    from runs.adhoc import for_windows
    from runs.models import RequirementsCache
    from systemconfig import runtime

    hours = runtime.get().requirements_cache_hours
    installs = not run.adhoc or run.lint_repo or for_windows(run.adhoc.get("module", ""))
    if not directory or hours <= 0 or not installs:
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
