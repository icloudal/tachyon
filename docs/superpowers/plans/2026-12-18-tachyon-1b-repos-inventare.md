# Tachyon 1b – Repositories und Inventare Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Git-Repositories (GitLab, Azure DevOps, allgemein) und Ansible-Inventare pro Projekt verwalten, Verbindung testen, Inventar als Gruppen/Hosts anzeigen.

**Architecture:** Apps `repos` und `inventories`. Git-Aufrufe nur über `repos/git.py` (Subprozess, Zeitlimit, keine Shell, keine Terminal-Abfrage, Host-Key-Prüfung an). Inventar-Auswertung nur über `inventories/parse.py` mit `ansible-inventory`, nur Plugins `ini` und `yaml`.

**Tech Stack:** wie 1a, dazu ansible-core 2.22 (als Programm aufgerufen), git.

**Spec:** `docs/superpowers/specs/2026-12-18-ansible-webapp-design.md`

## Global Constraints
- wie Plan 1a
- Git-URLs nur `https://` oder `ssh://`/`git@host:pfad`; keine `file://`, `ext::`, lokale Pfade, Optionen (`-`)
- Optional `TACHYON_GIT_ALLOWED_HOSTS` (Komma-Liste): wenn gesetzt, nur diese Hosts
- SSH: `StrictHostKeyChecking=yes` mit den im Repository hinterlegten Host-Schlüsseln, nie `no`
- Token nie in URL, Argumenten oder Logs; Übergabe per `GIT_ASKPASS`-Skript und Umgebungsvariable
- Statische Inventare: nur INI/YAML, YAML ohne `plugin:`; Auswertung mit `ANSIBLE_INVENTORY_ENABLED=ini,yaml`, Zeitlimit 20 s

## Review Focus
1. URL mit `--upload-pack=` oder `ext::sh -c` darf nie an git gelangen
2. Token taucht nie in Fehlermeldungen von git auf (maskieren)
3. Inventar-YAML mit `plugin: script` oder Jinja (`{{ lookup('pipe', ...) }}`) darf nichts ausführen
4. Repository mit Zugangsdaten eines anderen Projekts → abgelehnt
5. Zeitüberschreitung bei git/ansible-inventory → klare Meldung, kein hängender Prozess

### Task 1: Repository-Modell, URL-Prüfung, Ansichten
- Files: `repos/` (models `Repository(project, name, url, branch, credential→Credential null, ssh_known_hosts, created_by, updated_at)`, `validators.py`, forms, views, urls), templates, tests `tests/repos/`
- Produces: `repos.validators.validate_git_url(url: str) -> None`, `repos.validators.git_host(url) -> str`
- Tests: erlaubte/verbotene URLs (Tabelle), Host-Allowlist, Zugangsdaten nur gleiches Projekt und Art `token`/`ssh_key`, Rechte (view/edit), Audit, Löschen nur POST

### Task 2: Git-Anbindung und «Verbindung testen»
- Files: `repos/git.py`, View `repo_test` (POST, HTMX-Antwort), tests
- Produces: `repos.git.ls_remote(repo) -> list[str]` (Branches), `repos.git.GitError`, `repos.git.git_env(repo, workdir) -> dict` (für spätere Klone)
- Tests: echter Test gegen ein lokales Bare-Repo über einen Testhook (`TACHYON_GIT_TEST_ALLOW_FILE` nur in TACHYON_ENV=test), Token-Maskierung in Fehlermeldung, Zeitlimit, Umgebung enthält `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1`, keine Token in argv

### Task 3: Inventar-Modell, Auswertung, Anzeige
- Files: `inventories/` (models `Inventory(project, name, kind[static|repo], content, repository→Repository null, path, updated_at)`, `parse.py`, forms, views, urls), templates, tests
- Produces: `inventories.parse.parse_static(content: str, fmt: str) -> InventoryTree` (Gruppen, Hosts, Variablenanzahl), `InventoryError`
- Tests: INI und YAML werden zu Gruppen/Hosts; YAML mit `plugin:` abgelehnt; Jinja-Lookup wird nicht ausgeführt (Datei-Marker bleibt unberührt); Zeitlimit; Pfad im Repo ohne `..` und nicht absolut

### Task 4: Navigation, Seiten, Prüfskript
- Navigation «Projekt»: Repositories, Inventare; Screenshots prüfen; `scripts/check.sh` grün
