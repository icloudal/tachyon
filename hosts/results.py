"""Ergebnis pro Host aus der Job-Statistik (PLAY RECAP). Ohne Modelle, damit es auch die Datenmigration nutzen kann"""

COUNTS = ("ok", "changed", "failed", "unreachable", "skipped")
MAX_HOST = 255


def state_of(stats: dict) -> str:
    """unreachable > failed > changed > ok, wie in der Job-Liste"""
    if stats.get("unreachable"):
        return "unreachable"
    if stats.get("failed"):
        return "failed"
    if stats.get("changed"):
        return "changed"
    return "ok"


def parse(stats) -> list[tuple[str, str, dict]]:
    """(Host, Zustand, Zähler) für jeden gültigen Eintrag; Unbrauchbares wird übersprungen"""
    out = []
    for host, s in sorted((stats or {}).items()):
        if not isinstance(host, str) or not host or len(host) > MAX_HOST or not isinstance(s, dict):
            continue
        try:
            counts = {k: max(0, int(s.get(k) or 0)) for k in COUNTS}
        except (TypeError, ValueError):
            continue
        out.append((host, state_of(counts), counts))
    return out
