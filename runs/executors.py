"""Ausführung von Läufen

LocalExecutor: startet runner/job.py als Subprozess. Nur für Entwicklung und Tests, nicht isoliert.
KubernetesExecutor: siehe runs/kubernetes.py (je Lauf ein Job)
"""

import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import time

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from runner.job import RUNNER_ERROR
from runs.models import Run, RunLine
from runs.spec import build_spec, requirements_cache_spec

FLUSH_SECONDS = 0.4


HEARTBEAT_SECONDS = 15


class Heartbeat:
    """Lebenszeichen für laufende Jobs, höchstens alle 15 Sekunden ein Schreibzugriff"""

    def __init__(self, run: Run):
        self.pk = run.pk
        self.last = 0.0

    def beat(self) -> None:
        if time.monotonic() - self.last >= HEARTBEAT_SECONDS or not self.last:
            self.last = time.monotonic()
            Run.objects.filter(pk=self.pk).update(heartbeat_at=timezone.now())


HEADINGS = ("PLAY [", "PLAY RECAP", "TASK [", "RUNNING HANDLER [")
MAX_HEADINGS = 5000
TIMELINE_SECONDS = 5


class LineSink:
    """Schreibt Ausgabezeilen gebündelt in die Datenbank"""

    def __init__(self, run: Run):
        self.run = run
        self.buffer: list[RunLine] = []
        self.n = run.line_count
        self.last = time.monotonic()
        self.timeline = list(run.timeline or [])
        self.timeline_saved = (len(self.timeline), 0.0)

    def add(self, text: str) -> None:
        self.n += 1
        if text.startswith(HEADINGS) and len(self.timeline) < MAX_HEADINGS:
            self.timeline.append([self.n, round(time.time(), 1)])
        self.buffer.append(RunLine(run=self.run, n=self.n, text=text[:10000]))
        if time.monotonic() - self.last > FLUSH_SECONDS or len(self.buffer) > 200:
            self.flush()

    def flush(self) -> None:
        if self.buffer:
            with transaction.atomic():
                RunLine.objects.bulk_create(self.buffer)
                Run.objects.filter(pk=self.run.pk).update(line_count=self.n)
            self.buffer = []
        self.last = time.monotonic()
        count, saved = self.timeline_saved
        if len(self.timeline) != count and self.last - saved >= TIMELINE_SECONDS:
            self.save_timeline()

    def save_timeline(self) -> None:
        self.timeline_saved = (len(self.timeline), time.monotonic())
        Run.objects.filter(pk=self.run.pk).update(timeline=self.timeline)

    def close(self) -> None:
        self.flush()
        if len(self.timeline) != self.timeline_saved[0]:
            self.save_timeline()


_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def store_cache_digest(run: Run, text: str) -> None:
    from runs.models import RequirementsCache

    key, _, digest = text.partition(" ")
    if _HEX64.match(key) and _HEX64.match(digest):
        RequirementsCache.objects.update_or_create(project_id=run.project_id, key=key, defaults={"digest": digest})


def handle_event(run: Run, sink: LineSink, kind: str, text: str, state: dict) -> None:
    """Nach «P» läuft Code aus dem Repository mit derselben Benutzerkennung wie der Runner und kann eigene
    Zeilen schreiben. Commit und Cache-Digests gelten deshalb nur davor; Digests werden erst bei «P» gespeichert"""
    if kind == "L":
        sink.add(text)
    elif kind == "P":
        if not state.get("playbook"):
            state["playbook"] = True
            for digest in state.pop("digests", []):
                store_cache_digest(run, digest)
    elif kind == "C":
        if not state.get("playbook"):
            Run.objects.filter(pk=run.pk).update(commit=text[:64])
    elif kind == "S":
        try:
            state["stats"] = json.loads(text)
        except json.JSONDecodeError:
            pass
    elif kind == "Q":
        if not state.get("playbook"):
            state.setdefault("digests", []).append(text)
    elif kind == "F":
        from hosts.models import store_facts

        store_facts(run, text)
    elif kind == "U":
        from hosts.patches import store

        store(run, text)
    elif kind == "N":
        from runs.lint import add_finding

        add_finding(run, state, text)
    elif kind == "E":
        state["error"] = text[:2000]
        label = pgettext("job output", "Fehler")
        sink.add(f"[Tachyon] {label}: {text}")
    elif kind == "X":
        try:
            state["exit"] = int(text)
        except ValueError:
            state["exit"] = RUNNER_ERROR
    else:
        # Keine Protokollzeile (z. B. ein Python-Fehler des Runners): merken, damit der Lauf nicht ohne Grund
        # als Fehler endet. Nicht in die Ausgabe, dort stünden sonst auch harmlose Warnungen
        stray = state.setdefault("stray", [])
        stray.append(f"{kind}|{text}" if text else kind)
        del stray[:-20]


def stray_error(state: dict, returncode: int | None) -> None:
    """Runner ohne Ergebnis (X) beendet: Grund aus seinen letzten Zeilen in die Fehlermeldung"""
    if "exit" in state or state.get("error") or state.get("canceled"):
        return
    lines = [ln for ln in state.get("stray", []) if ln.strip()]
    detail = lines[-1] if lines else ""
    msg = _("Der Runner wurde ohne Ergebnis beendet (Exit-Code %(code)s).") % {"code": returncode}
    state["error"] = f"{msg} {detail}".strip()[:2000]


class LocalExecutor:
    def __init__(self):
        if settings.TACHYON_ENV == "prod":
            raise ImproperlyConfigured(
                "Der lokale Executor ist in Produktion nicht erlaubt, bitte TACHYON_EXECUTOR=kubernetes"
            )

    def execute(self, run: Run) -> dict:
        spec = build_spec(run)
        if cache := requirements_cache_spec(run, getattr(settings, "TACHYON_REQUIREMENTS_CACHE_DIR", "")):
            spec["requirements_cache"] = cache
        env = {
            # ansible-playbook liegt neben dem Interpreter (venv), auch wenn der Worker es nicht aktiviert hat
            "PATH": os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "/usr/bin:/bin")]),
            "LANG": "C.UTF-8",
            "PYTHONUNBUFFERED": "1",
            "HOME": tempfile.gettempdir(),
        }
        proc = subprocess.Popen(  # noqa: S603 (feste Argumente, Spezifikation über stdin)
            [sys.executable, "-m", "runner.job"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=settings.BASE_DIR,
            start_new_session=True,
        )
        proc.stdin.write(json.dumps(spec).encode())
        proc.stdin.close()
        del spec
        sink = LineSink(run)
        state: dict = {}
        fd = proc.stdout.fileno()
        buf = b""
        last_check = time.monotonic()
        canceled = False
        heartbeat = Heartbeat(run)
        while True:
            heartbeat.beat()
            ready, _, _ = select.select([fd], [], [], 0.5)
            if time.monotonic() - last_check > 1.0:
                last_check = time.monotonic()
                if not canceled and Run.objects.filter(pk=run.pk, cancel_requested=True).exists():
                    canceled = True
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                kind, _, text = raw.decode("utf-8", "replace").partition("|")
                handle_event(run, sink, kind, text, state)
        proc.wait()
        sink.close()
        state["canceled"] = canceled
        stray_error(state, proc.returncode)
        return state


def get_executor():
    name = getattr(settings, "TACHYON_EXECUTOR", "local")
    if name == "kubernetes":
        from runs.kubernetes import KubernetesExecutor

        return KubernetesExecutor()
    return LocalExecutor()


def finalize(run: Run, state: dict) -> Run:
    if state.get("canceled"):
        status = Run.Status.CANCELED
    elif "exit" not in state or state.get("exit") == RUNNER_ERROR:
        status = Run.Status.ERROR
    elif state["exit"] == 0:
        status = Run.Status.SUCCESS
    else:
        status = Run.Status.FAILED
    Run.objects.filter(pk=run.pk).update(
        status=status,
        finished_at=timezone.now(),
        exit_code=state.get("exit"),
        stats=state.get("stats", {}),
        error=state.get("error", ""),
    )
    run.refresh_from_db()
    from hosts.models import store
    from runs.lint import store_result

    store(run)
    store_result(run, state)
    return run
