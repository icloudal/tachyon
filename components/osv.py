"""Installierte Python-Pakete gegen OSV.dev (Schwachstellen) und PyPI (neueste Version) prüfen

OSV.dev bündelt u. a. die GitHub Advisory Database und die PyPA Advisory Database. Es werden nur Paketnamen und
Versionen gesendet, keine Daten aus Tachyon. Nur HTTPS zu den beiden offiziellen Hosts, mit Zeitlimit und Größenlimit
"""

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from importlib import metadata

from django.utils.translation import gettext as _
from packaging.version import InvalidVersion, Version

from components.cvss import base_score, level_for

OSV = "https://api.osv.dev/v1"
PYPI = "https://pypi.org/pypi"
ALLOWED_HOSTS = {"api.osv.dev", "pypi.org"}
TIMEOUT = 20
MAX_BYTES = 20 * 1024 * 1024
BATCH = 500
LEVELS = ("critical", "high", "medium", "low", "unknown")
RANK = {"critical": 5, "high": 4, "medium": 3, "low": 2, "unknown": 1, "none": 0}
SOURCE_LEVEL = {"CRITICAL": "critical", "HIGH": "high", "MODERATE": "medium", "MEDIUM": "medium", "LOW": "low"}
SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,100}$")


class SourceError(Exception):
    pass


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise SourceError(_("Nicht erlaubte Quelle: %(url)s") % {"url": url})


def _request(req: urllib.request.Request) -> dict:
    _check_url(req.full_url)
    ctx = ssl.create_default_context()
    try:
        # Schema und Host sind vorher geprüft (_check_url): nur https zu api.osv.dev und pypi.org
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:  # noqa: S310  # nosec B310
            raw = resp.read(MAX_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SourceError(
            _("%(host)s nicht erreichbar: %(error)s")
            % {"host": urllib.parse.urlsplit(req.full_url).hostname, "error": exc}
        ) from exc
    if len(raw) > MAX_BYTES:
        raise SourceError(_("Antwort zu gross"))
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise SourceError(_("Antwort nicht lesbar")) from exc


def _get_json(url: str) -> dict:
    _check_url(url)
    headers = {"Accept": "application/json", "User-Agent": "Tachyon"}
    return _request(urllib.request.Request(url, headers=headers))  # noqa: S310 (nur https zu erlaubten Hosts)


def _post_json(url: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Tachyon"}
    _check_url(url)
    return _request(urllib.request.Request(url, data=data, headers=headers, method="POST"))  # noqa: S310 (geprüft)


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def installed() -> list[tuple[str, str]]:
    seen = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            seen.setdefault(_normalize(name), dist.version)
    return sorted(seen.items())


def _version(text):
    try:
        return Version(str(text))
    except (InvalidVersion, TypeError):
        return None


def _severity(vuln: dict) -> tuple[str, float | None]:
    score = None
    for entry in vuln.get("severity") or []:
        if entry.get("type") == "CVSS_V3":
            score = base_score(entry.get("score", ""))
            if score is not None:
                break
    if score is not None:
        return level_for(score), score
    source = SOURCE_LEVEL.get(str((vuln.get("database_specific") or {}).get("severity", "")).upper())
    return source or "unknown", None


def _fixed(vuln: dict, name: str, current: Version | None) -> str | None:
    """Kleinste Version mit Fix oberhalb der installierten Version"""
    candidates = []
    for aff in vuln.get("affected") or []:
        pkg = aff.get("package") or {}
        if pkg.get("ecosystem") != "PyPI" or _normalize(pkg.get("name", "")) != name:
            continue
        for rng in aff.get("ranges") or []:
            for event in rng.get("events") or []:
                v = _version(event.get("fixed"))
                if v is not None and (current is None or v > current):
                    candidates.append(v)
    return str(min(candidates)) if candidates else None


def _latest(name: str, current: Version | None) -> tuple[str | None, str | None]:
    data = _get_json(f"{PYPI}/{name}/json")
    latest = (data.get("info") or {}).get("version")
    patch = None
    if current is not None:
        same_series = [
            v
            for v in (_version(k) for k, files in (data.get("releases") or {}).items() if files)
            if v is not None and not v.is_prerelease and v.release[:2] == current.release[:2] and v >= current
        ]
        patch = str(max(same_series)) if same_series else None
    return latest, patch


def _merge_same_cve(vulns: list[dict]) -> list[dict]:
    """GitHub und PyPA melden oft dieselbe CVE: einmal zeigen, mit der höchsten Bewertung"""
    by_key: dict[str, dict] = {}
    for v in sorted(vulns, key=lambda x: (RANK.get(x["level"], 0), x["score"] or 0), reverse=True):
        key = v["cve"] or v["id"]
        if key in by_key:
            keep = by_key[key]
            keep["also"].append(v["id"])
            keep["fixed"] = keep["fixed"] or v["fixed"]
            keep["summary"] = keep["summary"] or v["summary"]
        else:
            by_key[key] = v
    return list(by_key.values())


def scan() -> dict:
    pkgs = [(n, v) for n, v in installed() if SAFE_NAME.fullmatch(n)]
    ids: dict[str, list[str]] = {}
    for start in range(0, len(pkgs), BATCH):
        chunk = pkgs[start : start + BATCH]
        body = {"queries": [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in chunk]}
        results = _post_json(f"{OSV}/querybatch", body).get("results") or []
        for (name, _ver), res in zip(chunk, results, strict=False):
            found = [x["id"] for x in (res or {}).get("vulns") or [] if SAFE_ID.fullmatch(str(x.get("id", "")))]
            if found:
                ids[name] = found
    details = {}
    for vid in sorted({i for lst in ids.values() for i in lst}):
        details[vid] = _get_json(f"{OSV}/vulns/{vid}")

    warnings, components = [], []
    pypi_failed = 0
    counts = dict.fromkeys(LEVELS, 0)
    for name, version in pkgs:
        current = _version(version)
        try:
            latest, patch = _latest(name, current)
        except SourceError:
            latest, patch = None, None
            pypi_failed += 1
        vulns = []
        for vid in ids.get(name, []):
            v = details[vid]
            level, score = _severity(v)
            cve = next((a for a in v.get("aliases") or [] if str(a).startswith("CVE-")), "")
            summary = (v.get("summary") or v.get("details") or "").strip().splitlines()
            vulns.append(
                {
                    "id": vid,
                    "cve": cve,
                    "summary": (summary[0] if summary else "")[:240],
                    "level": level,
                    "score": score,
                    "fixed": _fixed(v, name, current),
                    "url": f"https://osv.dev/vulnerability/{vid}",
                    "also": [],
                }
            )
        vulns = _merge_same_cve(vulns)
        for v in vulns:
            counts[v["level"] if v["level"] in counts else "unknown"] += 1
        vulns.sort(key=lambda x: (RANK.get(x["level"], 0), x["score"] or 0), reverse=True)
        worst = vulns[0]["level"] if vulns else "none"
        components.append(
            {"name": name, "version": version, "latest": latest, "latest_patch": patch, "worst": worst, "vulns": vulns}
        )
    if pypi_failed:
        warnings.append(_("PyPI: neueste Version für %(n)s Paket(e) nicht abrufbar") % {"n": pypi_failed})
    components.sort(key=lambda c: (-RANK.get(c["worst"], 0), c["name"]))
    return {"components": components, "counts": counts, "warnings": warnings}
