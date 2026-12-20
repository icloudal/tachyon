"""Inventory-Datei aus dem Repository lesen, um vor dem ersten Job die Hosts zu kennen (z. B. für SSH-Host-Keys)

Flacher Klon wie beim Job. Ausgewertet werden nur die Datei selbst und die group_vars/host_vars daneben, ohne
Symlinks und ohne Vault-Dateien (ohne Passwort nicht lesbar und für Adressen nicht nötig). Gleiche Grenzen wie bei
statischen Inventories: nur ini/yaml, Zeitlimit, Größenlimit
"""

import shutil
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _

from inventories.parse import InventoryError, InventoryTree, _check_yaml, _run, prepare_workdir, tree_from_json
from repos.git import GitError, _check_url, git_env, run_git

MAX_BYTES = 1024 * 1024
MAX_VAR_FILES = 500
VAULT_HEADER = "$ANSIBLE_VAULT;"
YAML_SUFFIXES = (".yml", ".yaml")


def _inside(base: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
    except ValueError:
        return False
    return True


def _copy_vars(src_dir: Path, dest_dir: Path, repo_root: Path) -> None:
    """group_vars/host_vars übernehmen: nur normale Dateien im Repository, keine Vault-Inhalte"""
    count = 0
    for name in ("group_vars", "host_vars"):
        root = src_dir / name
        if not root.is_dir() or root.is_symlink():
            continue
        for path in sorted(root.rglob("*")):
            if count >= MAX_VAR_FILES:
                return
            if path.is_symlink() or not path.is_file() or not _inside(repo_root, path):
                continue
            if any(part.is_symlink() for part in path.relative_to(src_dir).parents if part != Path(".")):
                continue
            if path.stat().st_size > MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if text.lstrip().startswith(VAULT_HEADER) or "!vault" in text:
                continue
            target = dest_dir / path.relative_to(src_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            count += 1


def load_repo_inventory(inv) -> InventoryTree:
    repo = inv.repository
    if repo is None:
        raise InventoryError(_("Kein Repository hinterlegt"))
    timeout = int(getattr(settings, "TACHYON_GIT_CLONE_TIMEOUT", 120))
    try:
        _check_url(repo.url)
        with git_env(repo) as (env, work, secrets):
            dest = work / "repo"
            run_git(
                [
                    "clone",
                    "--quiet",
                    "--depth",
                    "1",
                    "--single-branch",
                    "--branch",
                    repo.branch,
                    "--",
                    repo.url,
                    str(dest),
                ],
                env,
                work,
                secrets,
                timeout=timeout,
            )
            src = dest / inv.path
            if src.is_symlink() or not src.is_file() or not _inside(dest, src):
                raise InventoryError(
                    _("%(path)s im Repository %(repo)s (Branch %(branch)s) nicht gefunden")
                    % {"path": inv.path, "repo": repo.name, "branch": repo.branch}
                )
            if src.stat().st_size > MAX_BYTES:
                raise InventoryError(_("%(path)s ist größer als 1 MB") % {"path": inv.path})
            content = src.read_text(encoding="utf-8", errors="replace")
            if src.suffix.lower() in YAML_SUFFIXES:
                _check_yaml(content)
            inv_dir = work / "inventory"
            inv_dir.mkdir()
            prepare_workdir(work)
            target = inv_dir / src.name
            target.write_text(content, encoding="utf-8")
            _copy_vars(src.parent, inv_dir, dest)
            shutil.rmtree(dest, ignore_errors=True)
            out = _run(target, work)
    except GitError as exc:
        raise InventoryError(f"Repository {repo.name}: {exc}") from exc
    return tree_from_json(out)
