"""Cache für Collections und Rollen aus requirements.yml

Ein Eintrag gehört zu einem Projekt und zu genau einem Inhalt der Requirements-Dateien (Schlüssel = Hash über
Projekt, Dateien, Galaxy-Server und ansible-core-Version). Tachyon kennt für jeden Eintrag die Prüfsumme, die der
Runner nach der frischen Installation gemeldet hat. Verwendet wird nur eine Kopie mit genau dieser Prüfsumme:
die Kopie wird beim Kopieren geprüft, nicht das Original, damit es zwischen Prüfen und Verwenden nicht mehr
verändert werden kann. Symlinks im Cache gelten als ungültig.
"""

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


def _files(root: Path):
    """Alle Dateien unter root, sortiert; ValueError bei Symlinks oder Sonderdateien"""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for d in dirnames:
            if os.path.islink(os.path.join(dirpath, d)):
                raise ValueError("Symlink im Cache")
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Symlink oder Sonderdatei im Cache")
            yield path


def copy_tree(src_root: Path, dst_root: Path) -> str:
    """Kopiert collections/ und roles/ und gibt die Prüfsumme der Kopie zurück"""
    h = hashlib.sha256()
    for part in PARTS:
        src = src_root / part
        if not src.is_dir():
            continue
        for path in _files(src):
            rel = path.relative_to(src_root)
            target = dst_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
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
    """True, wenn der Eintrag vorhanden war und die Kopie in work stimmt"""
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
    """Legt die frisch installierten Abhängigkeiten als neuen Eintrag ab und gibt die Prüfsumme zurück"""
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = cache_dir / f".tmp-{uuid.uuid4().hex}"
    digest = copy_tree(work, tmp)
    entry = cache_dir / key
    if entry.exists() or entry.is_symlink():
        old = cache_dir / f".old-{uuid.uuid4().hex}"
        os.replace(entry, old)
        shutil.rmtree(old, ignore_errors=True)
    os.replace(tmp, entry)
    return digest


def prune(cache_dir: Path, keep: set[str], max_age_seconds: float, now: float) -> None:
    """Alte Einträge und liegen gebliebene temporäre Ordner entfernen"""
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
