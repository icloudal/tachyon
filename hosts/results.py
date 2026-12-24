"""Result per host from the job statistics (PLAY RECAP). Without models, so that the data migration can use it too"""

COUNTS = ("ok", "changed", "failed", "unreachable", "skipped")
MAX_HOST = 255


def state_of(stats: dict) -> str:
    """unreachable > failed > changed > ok, as in the job list"""
    if stats.get("unreachable"):
        return "unreachable"
    if stats.get("failed"):
        return "failed"
    if stats.get("changed"):
        return "changed"
    return "ok"


def parse(stats) -> list[tuple[str, str, dict]]:
    """(host, state, counters) for every valid entry; unusable ones are skipped"""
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
