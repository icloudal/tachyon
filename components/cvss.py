"""CVSS v3.0/v3.1 base score according to the FIRST specification
(https://www.first.org/cvss/v3.1/specification-document)

Only the base score from the vector. CVSS v4 is not calculated here: the rating of the source is used for that"""

import math

WEIGHTS = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2},
    "AC": {"L": 0.77, "H": 0.44},
    "UI": {"N": 0.85, "R": 0.62},
    "C": {"H": 0.56, "L": 0.22, "N": 0.0},
    "I": {"H": 0.56, "L": 0.22, "N": 0.0},
    "A": {"H": 0.56, "L": 0.22, "N": 0.0},
}
PR_UNCHANGED = {"N": 0.85, "L": 0.62, "H": 0.27}
PR_CHANGED = {"N": 0.85, "L": 0.68, "H": 0.5}
REQUIRED = ("AV", "AC", "PR", "UI", "S", "C", "I", "A")


def _roundup(value: float) -> float:
    """Roundup from appendix A of specification 3.1 (avoids floating point errors)"""
    as_int = round(value * 100000)
    if as_int % 10000 == 0:
        return as_int / 100000.0
    return (math.floor(as_int / 10000) + 1) / 10.0


def base_score(vector: str) -> float | None:
    if not vector or not vector.startswith(("CVSS:3.0/", "CVSS:3.1/")):
        return None
    try:
        metrics = dict(part.split(":", 1) for part in vector.split("/")[1:])
    except ValueError:
        return None
    if any(m not in metrics for m in REQUIRED) or metrics["S"] not in ("U", "C"):
        return None
    try:
        changed = metrics["S"] == "C"
        av, ac, ui = (WEIGHTS[m][metrics[m]] for m in ("AV", "AC", "UI"))
        c, i, a = (WEIGHTS[m][metrics[m]] for m in ("C", "I", "A"))
        pr = (PR_CHANGED if changed else PR_UNCHANGED)[metrics["PR"]]
    except KeyError:
        return None
    iss = 1 - (1 - c) * (1 - i) * (1 - a)
    impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 if changed else 6.42 * iss
    exploitability = 8.22 * av * ac * pr * ui
    if impact <= 0:
        return 0.0
    total = 1.08 * (impact + exploitability) if changed else impact + exploitability
    return _roundup(min(total, 10))


def level_for(score: float | None) -> str:
    """Qualitative levels according to the specification: Critical 9.0–10.0, High 7.0–8.9, Medium 4.0–6.9, Low
    0.1–3.9"""
    if score is None:
        return "unknown"
    if score >= 9.0:
        return "critical"
    if score >= 7.0:
        return "high"
    if score >= 4.0:
        return "medium"
    if score > 0:
        return "low"
    return "none"
