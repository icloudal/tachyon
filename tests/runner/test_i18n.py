"""Meldungen des Runners in der Sprache des Jobs (spec["lang"]), Deutsch als Rückfall"""

import re

from runner import i18n
from runner.job import RUNNER_ERROR

from .test_job import execute, lines, make_repo, spec

LANGS = {"en", "es", "fr", "it", "pt-br", "zh-hans", "ja"}


def test_catalog_complete_and_placeholders_match():
    for text, tr in i18n.CATALOG.items():
        assert set(tr) == LANGS, text
        names = set(re.findall(r"{(\w+)}", text))
        for lang, value in tr.items():
            assert set(re.findall(r"{(\w+)}", value)) == names, (text, lang)


def test_catalog_matches_django_languages(settings):
    codes = {code.lower() for code, _name in settings.LANGUAGES} - {"de"}
    assert codes == LANGS


def test_every_runner_message_is_in_catalog():
    """Jeder Text, den der Runner mit t(...) ausgibt, hat Übersetzungen"""
    from pathlib import Path

    import runner

    src = (Path(runner.__file__).parent / "job.py").read_text(encoding="utf-8")
    used = set(re.findall(r'\bt\(\s*"((?:[^"\\]|\\.)*)"\s*[,)]', src))
    # mehrzeilige Texte (implizit verbundene Strings)
    for m in re.finditer(r"\bt\(\s*((?:\"[^\"]*\"\s*)+),", src):
        used.add("".join(re.findall(r'"([^"]*)"', m.group(1))))
    assert used, "keine Texte gefunden"
    assert {u for u in used if u not in i18n.CATALOG} == set()


def test_fallback_and_placeholders():
    assert i18n.t("Ungültiges Limit", "en") == "Invalid limit"
    assert i18n.t("Ungültiges Limit", "pt_BR") == "Limite inválido"
    assert i18n.t("Ungültiges Limit", "xx") == "Ungültiges Limit"
    assert i18n.t("Ungültiger Pfad: {path}", "en", path="a/b") == "Invalid path: a/b"
    assert i18n.t("unbekannt", "en") == "unbekannt"


def test_job_messages_in_language_of_job(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": "- hosts: all\n  gather_facts: false\n  tasks: []\n"})
    s = spec(bare, tmp_path / "out")
    s["playbook"] = "fehlt.yml"
    s["lang"] = "en"
    rc, events = execute(s)
    assert rc == RUNNER_ERROR
    assert "File not found in the repository: fehlt.yml" in lines(events, "E")
    s["lang"] = "de"
    _rc, events = execute(s)
    assert "Datei nicht im Repository gefunden: fehlt.yml" in lines(events, "E")
