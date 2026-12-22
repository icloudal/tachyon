"""Cache für Collections und Rollen aus requirements.yml

Ein Eintrag gehört zu einem Projekt und zu genau einem Inhalt der Requirements-Dateien (Schlüssel = Hash über
Projekt, Dateien, Galaxy-Server und ansible-core-Version). Tachyon kennt für jeden Eintrag die Prüfsumme, die der
Runner nach der frischen Installation gemeldet hat. Verwendet wird nur eine Kopie mit genau dieser Prüfsumme:
die Kopie wird beim Kopieren geprüft, nicht das Original, damit es zwischen Prüfen und Verwenden nicht mehr
verändert werden kann. Collections enthalten oft relative Symlinks (z. B. community.general): erlaubt sind nur
relative Ziele innerhalb desselben Ordners collections/ bzw. roles/; absolute oder hinausführende gelten als
ungültig, Sonderdateien ebenso.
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


def _link_target(path: Path, part_root: Path) -> str:
    """Ziel eines Symlinks, nur relativ und innerhalb von part_root; sonst ValueError"""
    target = os.readlink(path)
    if os.path.isabs(target):
        raise ValueError("Symlink mit absolutem Ziel im Cache")
    rel_dir = os.path.relpath(path.parent, part_root)
    resolved = os.path.normpath(os.path.join(rel_dir, target))
    if resolved == ".." or resolved.startswith(".." + os.sep) or os.path.isabs(resolved):
        raise ValueError("Symlink zeigt aus dem Cache hinaus")
    return target


def _entries(root: Path):
    """Alle Dateien und Symlinks unter root, sortiert: (Pfad, None) für Dateien, (Pfad, Ziel) für Symlinks.
    ValueError bei Sonderdateien oder unsicheren Symlinks"""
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
                raise ValueError("Sonderdatei im Cache")


def copy_tree(src_root: Path, dst_root: Path) -> str:
    """Kopiert collections/ und roles/ und gibt die Prüfsumme der Kopie zurück"""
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
