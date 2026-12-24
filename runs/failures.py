"""Card "What went wrong": errors of a job from the stored output, grouped by message

Only lines that are also in the output are read; the runner has already masked secrets there"""

import json
import re
from bisect import bisect_left

import yaml
from django.db.models import Q
from django.db.models.functions import Left

from runs.diagnose import hint_for, hints
from runs.models import Run

MAX_GROUPS = 5
MAX_HOSTS = 5
MAX_TASKS = 2
MAX_MESSAGE = 4000
# Upper limits for very large jobs: error lines, multi-line results (-vvv, YAML, ad hoc) and lines per result
MAX_FAILURES = 5000
MAX_BLOCKS = 50
BLOCK_LINES = 120

BAD = (Run.Status.FAILED, Run.Status.ERROR)
HEADINGS = ("TASK [", "RUNNING HANDLER [", "PLAY [")
HEADING = re.compile(r"^(?:TASK|RUNNING HANDLER) \[(.*?)\]?\s*\**\s*$")
FATAL = re.compile(
    r"^(?:fatal|failed): \[(?P<host>[^\]]+)\](?:: (?P<kind>FAILED|UNREACHABLE)!| \(item=.*?\)) =>(?P<data>.*)$", re.S
)
ADHOC = re.compile(r"^(?P<host>\S+) \| (?P<kind>FAILED|UNREACHABLE)(?:! =>|.*?>>)(?P<data>.*)$", re.S)
ADHOC_END = re.compile(r"\S+ \| [A-Z]+|\[(?:ERROR|WARNING|Tachyon)\]")
IGNORED = "...ignoring"
# Says nothing about the cause, then stderr tells more
GENERIC = re.compile(r"^(?:(?:The command exited with a )?non-zero return code\.?|MODULE FAILURE.*)$", re.S)
# Summary after a loop, the individual errors are above it
LOOP_END = ("All items completed", "One or more items failed")
KEYS = ("msg", "stderr", "module_stderr", "stdout", "module_stdout", "censored")
# Details that differ per host with the same cause (SSH messages)
PER_HOST = re.compile(r"\S+@\S+|\b\d{1,3}(?:\.\d{1,3}){3}\b|(?<=connect to host )\S+|(?<=resolve hostname )\S+")
CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]")


def _text(value) -> str:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        value = "\n".join(value)
    elif isinstance(value, (dict, list)) and value:
        value = json.dumps(value, ensure_ascii=False)
    return CONTROL.sub("", value).strip() if isinstance(value, str) else ""


def _field(raw: str, key: str) -> str:
    """A text field from broken or cut off JSON (or YAML)"""
    if m := re.search(rf'"{key}": ?"((?:[^"\\]|\\.)*)', raw, re.S):
        value = re.sub(r"\\u[0-9a-fA-F]{0,3}$", "", m[1])
        try:
            return json.loads(f'"{value}"', strict=False)
        except ValueError:
            return value
    m = re.search(rf"^\s*{key}: (.+)$", raw, re.M)
    return m[1] if m else ""


def _result(raw: str) -> dict:
    raw = raw.strip("\n")
    try:
        data = json.loads(raw, strict=False)
    except (ValueError, RecursionError):
        data = None
        if not raw.lstrip().startswith("{"):
            try:
                data = yaml.safe_load(raw)
            except (yaml.YAMLError, ValueError, RecursionError):
                data = None
            if isinstance(data, dict):
                # Only take over text: nested YAML references could explode when written out
                return {k: _text(v) for k, v in data.items() if k in KEYS and isinstance(v, str)}
    if isinstance(data, dict):
        return {k: _text(data.get(k)) for k in KEYS}
    return {k: _text(_field(raw, k)) for k in KEYS}


def message_of(raw: str) -> str:
    """Actual message of a result; empty if none can be found"""
    data = _result(raw)
    msg = data.get("msg", "")
    if not msg or GENERIC.match(msg):
        msg = next((data[key] for key in KEYS[1:] if data.get(key)), msg)
    if msg.startswith("Traceback (most recent call last)") and "\n" in msg:
        # With Python the cause comes last; move it to the front, otherwise it is missing in the shortened view
        trace, cause = msg.rsplit("\n", 1)
        msg = f"{cause}\n{trace}"
    return msg


def _blocks(run: Run, starts: list[int], adhoc: bool = False) -> dict[int, str]:
    """Following lines of multi-line results in one query: indented up to the closing bracket, for ad hoc commands
    ("host | FAILED | rc=1 >>") up to the next host"""
    where = Q()
    for n in starts:
        where |= Q(n__gt=n, n__lte=n + BLOCK_LINES)
    lines = dict(run.lines.filter(where).values_list("n", "text")) if starts else {}
    out = {}
    for start in starts:
        rows = []
        for n in range(start + 1, start + BLOCK_LINES + 1):
            text = lines.get(n)
            if text is None or (ADHOC_END.match(text) if adhoc else not text.startswith((" ", "}"))):
                break
            rows.append(text)
            if not adhoc and text.startswith("}"):
                break
        out[start] = "\n".join(rows)
    return out


def _collect(run: Run) -> tuple[list[dict], bool]:
    """Error lines with host and task, without ignored ones; plus whether there are any error lines at all"""
    where = Q(text__startswith="fatal: [") | Q(text__startswith="failed: [") | Q(text__startswith=IGNORED)
    if run.adhoc:
        where |= Q(text__contains=" | FAILED") | Q(text__contains=" | UNREACHABLE!")
    rows = []
    for n, text in run.lines.filter(where).order_by("n").values_list("n", "text")[:MAX_FAILURES].iterator(500):
        if text.startswith(IGNORED):
            rows.append((n, None))
        elif m := FATAL.match(text) or (run.adhoc and ADHOC.match(text)):
            data = m["data"].strip()
            # Keep only the message, a line can be 10,000 characters long
            row = {
                "n": n,
                "host": m["host"].split(" -> ")[0],
                "unreachable": m["kind"] == "UNREACHABLE",
                "item": m["kind"] is None,
                "message": "" if data in ("", "{") else message_of(data),
                "open": data if data in ("", "{") else None,
                "adhoc": text.rstrip().endswith(">>"),
            }
            rows.append((n, row))
    if not any(row for _n, row in rows):
        return [], False

    heads = Q()
    for prefix in HEADINGS:
        heads |= Q(text__startswith=prefix)
    query = run.lines.filter(heads, n__lt=rows[-1][0]).order_by("n").annotate(head=Left("text", 400))
    starts, names = [], []
    for n, head in query.values_list("n", "head").iterator():
        m = HEADING.match(head)
        starts.append(n)
        names.append(m[1] if m else "")

    found, current, per_host, last = [], None, {}, ""
    for n, row in rows:
        pos = bisect_left(starts, n) - 1
        if pos != current:
            current, per_host, last = pos, {}, ""
        if row is None:
            # Applies to the host of the last error line, for loops to all its entries in this task
            for f in per_host.pop(last, []):
                f["ignored"] = True
            continue
        last = row["host"]
        if not row["item"] and last in per_host and row["message"].startswith(LOOP_END):
            continue
        row |= {"pos": pos, "task": names[pos] if pos >= 0 else (run.adhoc or {}).get("module", "")}
        per_host.setdefault(last, []).append(row)
        found.append(row)
    return [f for f in found if not f.get("ignored")], True


def _without_rescued(run: Run, found: list[dict]) -> list[dict]:
    """Leave out errors caught with rescue. Ansible only counts them per host: the remaining ones are its last"""
    stats = run.stats if isinstance(run.stats, dict) else {}
    tasks: dict[str, list[int]] = {}
    for f in found:
        seen = tasks.setdefault(f["host"], [])
        if f["pos"] not in seen:
            seen.append(f["pos"])
    keep = {}
    for host, seen in tasks.items():
        s = stats.get(host) or {}
        if s.get("rescued"):
            real = int(s.get("failed") or 0) + int(s.get("unreachable") or 0)
            seen = seen[-real:] if real else []
        keep[host] = set(seen)
    return [f for f in found if f["pos"] in keep[f["host"]]]


def _key(f: dict) -> tuple:
    if not f["message"]:
        return ("", f["pos"])
    text = re.sub(rf"(?<![\w.-]){re.escape(f['host'])}(?![\w-])", "·", f["message"])
    if f["unreachable"]:
        text = PER_HOST.sub("·", text)
    # Without stderr, "non-zero return code" in two tasks is not the same error
    return (text, f["pos"] if GENERIC.match(f["message"]) else None)


def _error_lines(run: Run) -> list[dict]:
    """Without an error on a host: messages of Ansible itself (syntax, missing role …)"""
    where = Q(text__startswith="ERROR! ") | Q(text__startswith="[ERROR]: ")
    out = {}
    for n, text in run.lines.filter(where).order_by("n").values_list("n", "text")[: MAX_GROUPS * 10]:
        message = _text(text.split(" ", 1)[1])
        if message:
            out.setdefault(message, {"n": n, "tasks": ["Ansible"], "hosts": [], "message": message})
    return list(out.values())


def _job_error(run: Run) -> dict:
    """Error of the runner itself (timeout, cloning …), also in the output as "[Tachyon] Error: …" """
    where = Q(text__startswith="[Tachyon]", text__contains=run.error.strip())
    n = run.lines.filter(where).order_by("-n").values_list("n", flat=True).first()
    return {"n": n, "tasks": ["Tachyon"], "hosts": [], "message": _text(run.error)}


def failures(run: Run) -> dict | None:
    """Content of the card, None without errors: entries, number of further messages and remaining solution hints"""
    if run.status not in BAD:
        return None
    found, any_host = _collect(run)
    found = _without_rescued(run, found)
    for adhoc in (False, True):
        todo = [f for f in found if f["open"] is not None and f["adhoc"] == adhoc][:MAX_BLOCKS]
        texts = _blocks(run, [f["n"] for f in todo], adhoc)
        for f in todo:
            block = texts[f["n"]]
            f["message"] = _text(block) if adhoc else message_of(f["open"] + "\n" + block)

    groups: dict[tuple, dict] = {}
    for f in found:
        g = groups.setdefault(_key(f), {"n": f["n"], "tasks": [], "hosts": {}, "message": f["message"]})
        g["last"] = f["n"]
        g["hosts"][f["host"]] = True
        if f["task"] and f["task"] not in g["tasks"]:
            g["tasks"].append(f["task"])
    entries = list(groups.values())
    if not any_host:
        entries = _error_lines(run)
    if run.error.strip():
        entries.insert(0, _job_error(run))

    # Every solution hint only once, at the first matching entry
    used, rest = [], []
    for i, e in enumerate(entries):
        hint = hint_for(e["message"])
        if hint and hint not in used:
            used.append(hint)
            if i < MAX_GROUPS:
                e["hint"] = hint
            else:
                rest.append(hint)
    if not any_host:
        rest += [h for h in hints(run) if h not in used]
    if not entries and not rest:
        return None
    for e in entries[:MAX_GROUPS]:
        hosts, tasks, message = list(e["hosts"]), e["tasks"], e["message"]
        e |= {"hosts": hosts[:MAX_HOSTS], "more_hosts": max(0, len(hosts) - MAX_HOSTS)}
        e |= {"tasks": tasks[:MAX_TASKS], "more_tasks": max(0, len(tasks) - MAX_TASKS)}
        if len(message) > MAX_MESSAGE:
            e["message"] = message[:MAX_MESSAGE] + " …"
    return {"entries": entries[:MAX_GROUPS], "more": max(0, len(entries) - MAX_GROUPS), "hints": rest}
