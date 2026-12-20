# Tachyon 1c – Vorlagen und Läufe Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Vorlagen anlegen, Läufe (Testlauf `--check --diff` oder echt) starten, live verfolgen, abbrechen, Verlauf mit Host-Zusammenfassung.

**Architecture:**
- `runner/job.py`: eigenständiges Modul, das aus einer JSON-Spezifikation (über stdin) klont, Dateien anlegt, `ansible-playbook` startet und Zeilen ausgibt. Läuft lokal als Subprozess (Entwicklung) und später unverändert im Kubernetes-Pod.
- `runs/executors.py`: Schnittstelle `Executor.start(run)`; `LocalExecutor` (nur TACHYON_ENV dev/test), `KubernetesExecutor` (Job-Manifest, Stufe 0/1d auf echtem k3s).
- Celery-Task `runs.tasks.execute_run(run_id)`; Redis für Queue und Cache.
- Live-Ausgabe: htmx-Abfrage jede Sekunde ab Zeilen-Offset (Ruling: statt WebSocket, einfacher abzusichern, funktioniert hinter jedem Proxy; kann später ersetzt werden).

**Tech Stack:** wie 1b, dazu celery, redis (Python), kubernetes (Python-Client).

**Spec:** `docs/superpowers/specs/2026-12-18-ansible-webapp-design.md`

## Global Constraints
- wie 1a/1b
- Geheimnisse gelangen nur über stdin/Secret an den Lauf, nie in argv, Umgebung des Web-Prozesses oder Ausgabe (Maskierung jeder bekannten Geheimnis-Zeichenkette)
- Host-Key-Prüfung bleibt an; Host-Schlüssel der Zielserver im Inventar hinterlegt
- LocalExecutor in TACHYON_ENV=prod verboten (Start bricht ab)
- Pfade aus dem Repository (Playbook, Inventar) relativ und innerhalb des Klons (realpath-Prüfung)
- Zeitlimit pro Lauf (Standard 3600 s), Abbruch beendet die ganze Prozessgruppe

## Review Focus
1. Playbook-Pfad mit Symlink nach außerhalb des Klons → abgelehnt
2. Geheimnis erscheint in Ausgabe (z. B. `debug: var=vault_pw`) → maskiert
3. Zwei gleichzeitige Starts derselben Vorlage → beide korrekt, keine vermischte Ausgabe
4. Abbrechen während `git clone` oder während Ansible → Lauf «abgebrochen», keine Restprozesse
5. Extra-Variablen mit YAML-Tags (`!!python/object`) → abgelehnt

### Task 1: Vorlagen (Modell, Formular, Seiten)
- `templates_app` → App-Name `playbooks`: `Template(project, name, description, repository, playbook, inventory, ssh_credential, vault_credential, become_credential, extra_vars, limit, tags, timeout_seconds)`; Inventar bekommt `ssh_known_hosts`
- Tests: Zugangsdaten nur gleiches Projekt und passende Art; extra_vars nur YAML-Mapping (safe_load), Pfadprüfung, Limit/Tags Zeichenprüfung, Rechte

### Task 2: runner/job.py
- Spezifikation (dict) → Ablauf; Ausgabe zeilenweise mit Präfix-Protokoll (`L|` Text, `C|` Commit, `S|` Statistik-JSON, `E|` Fehler)
- Tests: echter Lauf mit lokalem Bare-Repo und `connection: local`-Playbook (check und echt), Recap-Auswertung, Maskierung, Symlink-Ausbruch, Zeitlimit

### Task 3: Run-Modell, LocalExecutor, Celery-Task, Abbruch
- `Run(project, template, mode, status, commit, created_by, created_at, started_at, finished_at, output, line_count, stats, error, cancel_requested)`
- Tests: Task führt Lauf aus und speichert Status/Statistik/Ausgabe; Abbruch; Parallelität; prod verbietet LocalExecutor

### Task 4: Seiten Läufe (Liste mit Filtern, Live-Vollbild, Abbrechen), Start aus Vorlage
- Tests: Rechte (run), Live-Endpunkt liefert nur neue Zeilen, Abbrechen nur POST, Ausgabe escaped

### Task 5: KubernetesExecutor (Job-Manifest) und Redis-Cache in Produktion
- Tests: Manifest erfüllt Sicherheitsvorgaben (runAsNonRoot, readOnlyRootFilesystem, drop ALL, seccomp RuntimeDefault, Ressourcengrenzen, activeDeadlineSeconds, kein ServiceAccount-Token, Secret statt Umgebung); CACHES nutzt Redis wenn TACHYON_REDIS_URL gesetzt, prod ohne Redis bricht ab
