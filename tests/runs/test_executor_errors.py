"""Ein abgestürzter Runner muss einen lesbaren Grund hinterlassen"""

import io

from runner import job
from runs.executors import handle_event, stray_error


def test_runner_crash_becomes_error_line(monkeypatch):
    def boom(spec, out):
        raise KeyError("inventory")

    monkeypatch.setattr(job, "_run", boom)
    out = io.StringIO()
    assert job.run({"ssh_key": "geheim"}, out) == job.RUNNER_ERROR
    lines = out.getvalue().splitlines()
    assert lines[0].startswith("E|Interner Fehler im Runner: KeyError") and lines[-1] == f"X|{job.RUNNER_ERROR}"


def test_runner_crash_masks_secrets(monkeypatch):
    def boom(spec, out):
        raise ValueError("Passwort geheim-123 falsch")

    monkeypatch.setattr(job, "_run", boom)
    out = io.StringIO()
    job.run({"ssh_key": "geheim-123"}, out)
    assert "geheim-123" not in out.getvalue()


def test_stray_lines_explain_missing_exit():
    state = {}
    handle_event(None, None, "Traceback (most recent call last):", "", state)
    handle_event(None, None, "TypeError: expected str", "", state)
    stray_error(state, 1)
    assert "ohne Ergebnis" in state["error"] and "TypeError: expected str" in state["error"]
    done = {"exit": 0}
    stray_error(done, 0)
    assert "error" not in done


def test_error_prefix_and_spec_language(db, settings):
    """«[Tachyon] Fehler:» in der Sprache des Jobs, als Fehlerzeile erkannt in jeder Sprache"""
    from django.utils import translation

    from ui.templatetags.ui import line_class

    with translation.override("en"):
        from django.utils.translation import pgettext

        label = pgettext("job output", "Fehler")
    assert label == "Error"
    assert line_class(f"[Tachyon] {label}: x") == "l-failed"
    assert line_class("[Tachyon] Fehler: x") == "l-failed"
    assert line_class("[Tachyon] Erreur: x") == "l-failed"
