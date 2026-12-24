"""Fetch the SSH host keys of the servers (ssh-keyscan), so that Ansible can connect with strict checking

Fetching does not replace checking: the fingerprints are shown and only taken over after confirmation"""

import base64
import hashlib
import re
import shutil
import subprocess
from collections import defaultdict
from dataclasses import dataclass

from django.conf import settings
from django.utils.translation import gettext as _

MAX_HOSTS = 100
TIMEOUT_PER_HOST = 5
KEY_TYPES = "ed25519,ecdsa,rsa"
_ADDRESS = re.compile(r"[A-Za-z0-9._:\[\]-]{1,253}")


class KeyscanError(Exception):
    pass


@dataclass
class FoundKey:
    host: str
    line: str
    key_type: str
    fingerprint: str


def valid_address(address: str) -> bool:
    return bool(address) and not address.startswith("-") and bool(_ADDRESS.fullmatch(address))


def fingerprint(line: str) -> str:
    """Like ssh-keygen -l: SHA256 of the key, Base64 without padding"""
    blob = base64.b64decode(line.split()[2])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _binary() -> str:
    name = getattr(settings, "TACHYON_KEYSCAN_BINARY", "ssh-keyscan")
    resolved = shutil.which(name)
    if resolved is None:
        raise KeyscanError(_("%(name)s not found, is openssh-client installed?") % {"name": name})
    return resolved


def scan(targets: dict[str, tuple[str, int]]) -> list[FoundKey]:
    by_port: dict[int, dict[str, str]] = defaultdict(dict)
    for host, (address, port) in list(targets.items())[:MAX_HOSTS]:
        if valid_address(address) and 0 < int(port) < 65536:
            by_port[int(port)][address] = host
    binary = _binary() if by_port else None
    found: list[FoundKey] = []
    for port, addresses in sorted(by_port.items()):
        proc = subprocess.run(  # noqa: S603 (fixed arguments, addresses checked, no shell)
            [binary, "-T", str(TIMEOUT_PER_HOST), "-p", str(port), "-t", KEY_TYPES, "-f", "-"],
            input="\n".join(addresses) + "\n",
            capture_output=True,
            text=True,
            timeout=TIMEOUT_PER_HOST * len(addresses) + 10,
            check=False,
        )
        for line in proc.stdout.splitlines():
            parts = line.split()
            if len(parts) != 3 or line.startswith("#"):
                continue
            address = parts[0][1:].split("]:")[0] if parts[0].startswith("[") else parts[0]
            host = addresses.get(address)
            if host is None:
                continue
            try:
                found.append(FoundKey(host, line.strip(), parts[1], fingerprint(line)))
            except (ValueError, IndexError):
                continue
    return sorted(found, key=lambda f: (f.host, f.key_type))


def _entries(text: str) -> dict[tuple[str, str], str]:
    """(address, key type) -> key from known_hosts; lines with several names count per name"""
    out = {}
    for ln in (text or "").splitlines():
        parts = ln.split()
        if len(parts) < 3 or ln.lstrip().startswith(("#", "@")):
            continue
        for name in parts[0].split(","):
            out[(name, parts[1])] = parts[2]
    return out


def classify(existing: str, found: FoundKey) -> str:
    """new: host still unknown, known: stored identically, changed: host known, but with a different key.

    A different key type for a known host also counts as "changed": otherwise an attacker with their own Ed25519 key
    could pass as "new" and push out the real RSA entry"""
    name, key_type, key = found.line.split()[:3]
    stored = {t: k for (n, t), k in _entries(existing).items() if n == name}
    if not stored:
        return "new"
    return "known" if stored.get(key_type) == key else "changed"


def other_entries(existing: str, found: FoundKey) -> int:
    """Other stored entries of the same host (other key types) that are dropped when taking over"""
    name, key_type = found.line.split()[:2]
    return sum(1 for n, t in _entries(existing) if n == name and t != key_type)


# Strength of the key types: Ed25519 before ECDSA before RSA
KEY_RANK = {
    "ssh-ed25519": 0,
    "ecdsa-sha2-nistp521": 1,
    "ecdsa-sha2-nistp384": 1,
    "ecdsa-sha2-nistp256": 1,
    "ssh-rsa": 2,
}


def strongest(found: list[FoundKey]) -> list[FoundKey]:
    """Only the strongest key per host. When connecting, OpenSSH prefers the types in known_hosts, so a single entry
    per host is enough"""
    best: dict[str, FoundKey] = {}
    for f in found:
        cur = best.get(f.host)
        if cur is None or KEY_RANK.get(f.key_type, 9) < KEY_RANK.get(cur.key_type, 9):
            best[f.host] = f
    return [f for f in found if best.get(f.host) is f]


def merge(existing: str, lines: list[str]) -> str:
    """Append new keys. An entry replaces all previous entries of the same host (changed key or weaker types) instead
    of standing next to them"""
    current = [ln for ln in (existing or "").splitlines() if ln.strip()]
    for ln in lines:
        if ln in current and len([c for c in current if c.split()[:1] == ln.split()[:1]]) == 1:
            continue
        name = ln.split()[0]
        current = [c for c in current if not (len(c.split()) >= 3 and c.split()[0] == name)]
        current.append(ln)
    return "\n".join(current)
