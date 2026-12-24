"""Cache for collections and roles from requirements.yml

An entry belongs to one project and to exactly one content of the requirements files (key = hash of project, files,
Galaxy server and ansible-core version). For every entry Tachyon knows the checksum that the runner reported after
the fresh installation. Only a copy with exactly this checksum is used: the copy is checked while copying, not the
original, so that it can no longer be changed between checking and using. Collections often contain relative
symlinks (e.g. community.general): only relative targets within the same folder collections/ or roles/ are allowed;
absolute ones or ones leading outside count as invalid, special files too."""

import hashlib
import os
import shutil
import uuid
from importlib import metadata
from pathlib import Path

PARTS = ("collections", "roles")


def cache_key(scope: str, repo_dir: Path, rels: list[str], galaxy_url: str = "") -> str:
    h = hashlib.sha256()
    try:
        core = metadata.version("ansible-core")
    except metadata.PackageNotFoundError:
        core = "?"
    for part in (scope, galaxy_url, core):
        h.update(part.encode() + b"\0")
    for rel in sorted(rels):
        h.update(rel.encode() + b"\0" + (repo_dir / rel).read_bytes() + b"\0")
    return h.hexdigest()


def _link_target(path: Path, part_root: Path) -> str:
    """Target of a symlink, only relative and within part_root; else ValueError"""
    target = os.readlink(path)
    if os.path.isabs(target):
        raise ValueError("Symlink with an absolute target in the cache")
    rel_dir = os.path.relpath(path.parent, part_root)
    resolved = os.path.normpath(os.path.join(rel_dir, target))
    if resolved == ".." or resolved.startswith(".." + os.sep) or os.path.isabs(resolved):
        raise ValueError("Symlink points outside the cache")
    return target


def _entries(root: Path):
    """All files and symlinks below root, sorted: (path, None) for files, (path, target) for symlinks. ValueError for
    special files or unsafe symlinks"""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        links = [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
        for d in links:
            dirnames.remove(d)
        for name in sorted(filenames + links):
            path = Path(dirpath) / name
            if path.is_symlink():
                yield path, _link_target(path, root)
            elif path.is_file():
                yield path, None
            else:
                raise ValueError("Special file in the cache")


def copy_tree(src_root: Path, dst_root: Path) -> str:
    """Copies collections/ and roles/ and returns the checksum of the copy"""
    h = hashlib.sha256()
    for part in PARTS:
        src = src_root / part
        if not src.is_dir() or src.is_symlink():
            continue
        for path, link in _entries(src):
            rel = path.relative_to(src_root)
            target = dst_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if link is not None:
                os.symlink(link, target)
                h.update(f"{rel.as_posix()}\0L\0{link}\0".encode())
                continue
            with open(path, "rb") as fin, open(target, "wb") as fout:
                fh = hashlib.sha256()
                while chunk := fin.read(1 << 20):
                    fh.update(chunk)
                    fout.write(chunk)
            executable = os.stat(path).st_mode & 0o111
            os.chmod(target, 0o755 if executable else 0o644)
            h.update(f"{rel.as_posix()}\0{1 if executable else 0}\0".encode() + fh.digest())
    return h.hexdigest()


def clear(work: Path) -> None:
    for part in PARTS:
        shutil.rmtree(work / part, ignore_errors=True)


def load(cache_dir: Path, key: str, expected: str, work: Path) -> bool:
    """True if the entry existed and the copy in work is right"""
    entry = cache_dir / key
    if not expected or not entry.is_dir() or entry.is_symlink():
        return False
    try:
        ok = copy_tree(entry, work) == expected
    except (OSError, ValueError):
        ok = False
    if not ok:
        clear(work)
    return ok


def store(work: Path, cache_dir: Path, key: str) -> str:
    """Stores the freshly installed dependencies as a new entry and returns the checksum"""
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = cache_dir / f".tmp-{uuid.uuid4().hex}"
    try:
        digest = copy_tree(work, tmp)
    except (OSError, ValueError):
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    entry = cache_dir / key
    if entry.exists() or entry.is_symlink():
        old = cache_dir / f".old-{uuid.uuid4().hex}"
        os.replace(entry, old)
        shutil.rmtree(old, ignore_errors=True)
    os.replace(tmp, entry)
    return digest


def prune(cache_dir: Path, keep: set[str], max_age_seconds: float, now: float) -> None:
    """Remove old entries and leftover temporary folders"""
    if not cache_dir.is_dir():
        return
    for child in cache_dir.iterdir():
        try:
            age = now - child.lstat().st_mtime
        except OSError:
            continue
        stale = child.name.startswith((".tmp-", ".old-")) and age > 3600
        if stale or (child.name not in keep and age > max_age_seconds):
            if child.is_symlink() or child.is_file():
                child.unlink(missing_ok=True)
            else:
                shutil.rmtree(child, ignore_errors=True)
