# Tachyon 1a – Fundament Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lauffähiges, sicheres Django-Grundgerüst für Tachyon mit Anmeldung, Projekten, Rollen, verschlüsselten Zugangsdaten, Prüfprotokoll und eigener Oberfläche.

**Architecture:** Ein Django-Projekt `tachyon` (Einstellungen aus Umgebungsvariablen), Apps `accounts`, `projects`, `credentials`, `audit`, `ui`. PostgreSQL in Entwicklung und Tests. Keine Läufe, keine Repos in diesem Plan (Plan 1b/1c).

**Tech Stack:** Python 3.13, Django 5.2 LTS (Support bis April 2028), psycopg 3, cryptography (AES-GCM), argon2-cffi, django-csp, HTMX (lokal ausgeliefert, kein CDN), pytest + pytest-django, Ruff, Bandit, pip-audit, pip-tools (Hashes).

**Spec:** `docs/superpowers/specs/2026-12-18-ansible-webapp-design.md`

## Global Constraints

- Name «Tachyon» nur in `tachyon/branding.py` (`APP_NAME = "Tachyon"`, `APP_AUTHOR = "icloudal"`); überall sonst daraus lesen
- Sprache der Oberfläche: Deutsch; UI-Sätze ohne Punkt am Ende
- Keine Geheimnisse im Repo; alle Geheimnisse aus Umgebungsvariablen; fehlt eines in Produktion → Start bricht ab
- `DJANGO_SETTINGS_MODULE=tachyon.settings` mit `TACHYON_ENV` = `dev` | `test` | `prod`
- Produktion: `python manage.py check --deploy` ohne Warnungen
- Abhängigkeiten nur aus `requirements.txt` mit `--require-hashes`
- Tests zuerst (TDD), jede Funktion mit Test
- Klartext-Geheimnisse erscheinen nie in DB, Logs, Templates, Prüfprotokoll oder Fehlermeldungen

## Review Focus

1. Zugangsdaten bearbeiten: leeres Geheimnisfeld darf das gespeicherte Geheimnis nicht überschreiben oder anzeigen
2. Falscher oder fehlender Schlüssel (`TACHYON_ENCRYPTION_KEYS`): Entschlüsseln schlägt mit klarer Meldung fehl, nie mit Teil-Klartext
3. Benutzer ohne Mitgliedschaft ruft Projekt-URL direkt auf → 404 (nicht 403, damit Projektnamen nicht erraten werden)
4. Prüfprotokoll: Ändern oder Löschen eines Eintrags über ORM und über SQL schlägt fehl
5. Viele Fehlanmeldungen: Sperre pro Benutzername und pro IP, ohne zu verraten, ob der Benutzer existiert

---

### Task 1: Projektgerüst und sichere Einstellungen

**Files:**
- Create: `pyproject.toml` (Ruff, pytest), `requirements.in`, `requirements-dev.in`, `requirements.txt`, `requirements-dev.txt` (mit Hashes), `manage.py`, `tachyon/__init__.py`, `tachyon/branding.py`, `tachyon/settings.py`, `tachyon/urls.py`, `tachyon/asgi.py`, `tachyon/wsgi.py`, `tachyon/health.py`, `compose.dev.yml` (postgres 17, redis 7, nur 127.0.0.1), `.env.example`, `.gitignore`, `scripts/check.sh` (ruff, bandit, pip-audit, pytest, check --deploy)
- Test: `tests/test_settings.py`, `tests/test_health.py`

**Interfaces:**
- Produces: `tachyon.settings` liest `TACHYON_ENV`, `DJANGO_SECRET_KEY`, `DATABASE_URL`-Teile (`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`), `TACHYON_ALLOWED_HOSTS` (Komma-Liste), `TACHYON_CSRF_TRUSTED_ORIGINS`, `TACHYON_ENCRYPTION_KEYS`; Funktion `tachyon.settings.require_env(name: str) -> str` (wirft `ImproperlyConfigured`); URL `/healthz` → `{"status": "ok"}`

- [ ] Test: `test_prod_requires_secret_key` (prod ohne `DJANGO_SECRET_KEY` → `ImproperlyConfigured`), `test_prod_security_flags` (prod: `DEBUG is False`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_HSTS_SECONDS >= 31536000`, `SECURE_CONTENT_TYPE_NOSNIFF`, `X_FRAME_OPTIONS == "DENY"`, `SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")`, `PASSWORD_HASHERS[0]` ist Argon2), `test_check_deploy_clean` (prod-Umgebung mit Testwerten, `call_command("check", deploy=True, fail_level="WARNING")` wirft nicht), `test_healthz` (200, JSON)
- [ ] Run → FAIL; implementieren; Run → PASS
- [ ] Commit

### Task 2: Benutzer und Anmeldung

**Files:**
- Create: `accounts/` (models.py `User(AbstractUser)` mit `display_name`; `throttle.py`; views Login/Logout; templates), Migration
- Test: `tests/accounts/test_login.py`, `tests/accounts/test_throttle.py`

**Interfaces:**
- Produces: `AUTH_USER_MODEL = "accounts.User"`; `accounts.throttle.is_locked(username: str, ip: str) -> bool`, `register_failure(username: str, ip: str) -> None`, `reset(username: str, ip: str) -> None` (Cache-basiert, Grenze 5 Fehlversuche/15 Min pro Benutzername und 20 pro IP); URLs `login`, `logout` (POST only)

- [ ] Tests: richtige Anmeldung → Weiterleitung auf `/`; falsches Passwort und unbekannter Benutzer liefern dieselbe Meldung «Anmeldung fehlgeschlagen»; nach 5 Fehlversuchen ist auch das richtige Passwort gesperrt (Meldung «Zu viele Versuche, bitte später erneut versuchen»); Logout per GET → 405; Session-ID wechselt nach Anmeldung; Passwort-Validatoren (Mindestlänge 12) aktiv
- [ ] Run → FAIL; implementieren; Run → PASS
- [ ] Commit

### Task 3: Prüfprotokoll (nur anhängen)

**Files:**
- Create: `audit/` (models.py `AuditEvent`, `record.py`, Migration mit PostgreSQL-Trigger gegen UPDATE/DELETE)
- Test: `tests/audit/test_audit.py`

**Interfaces:**
- Produces: `audit.record.record(action: str, *, actor=None, project=None, target: str = "", data: dict | None = None, request=None) -> AuditEvent` (speichert Zeit, Akteur, IP, Aktion, Ziel, Daten; Schlüssel in `data`, die `secret|password|token|key` enthalten, werden als `"***"` gespeichert)

- [ ] Tests: `record` legt Eintrag an; `event.save()` auf bestehendem Eintrag → Fehler; `delete()` → Fehler; rohes SQL `UPDATE`/`DELETE` → `django.db.Error`; Maskierung von `{"password": "x", "nested": {"api_token": "y"}}`
- [ ] Run → FAIL; implementieren; Run → PASS
- [ ] Commit

### Task 4: Projekte, Mitgliedschaften, Rollen

**Files:**
- Create: `projects/` (models `Project(name, slug unique, description, created_by, created_at)`, `Membership(project, user, role)`; `permissions.py`; views Liste/Anlegen/Detail/Mitglieder; templates), Migration
- Test: `tests/projects/test_permissions.py`, `tests/projects/test_views.py`

**Interfaces:**
- Consumes: `audit.record.record`
- Produces: `projects.models.Role` (TextChoices `owner`, `manager`, `runner`, `guest`); `projects.permissions.can(user, project, action: str) -> bool` mit Aktionen `view`, `run`, `edit`, `manage_members`, `delete`; Matrix: guest=view; runner=view,run; manager=view,run,edit; owner=alle; Superuser=alle. `projects.permissions.get_project_or_404(user, slug, action)` liefert 404 ohne Mitgliedschaft und 403 bei fehlender Aktion

- [ ] Tests: komplette Rollen-Matrix (parametrisiert); Nicht-Mitglied → 404; Gast ruft Bearbeiten auf → 403; Ersteller wird automatisch Owner; letzter Owner kann sich nicht entfernen; jede Änderung erzeugt Audit-Eintrag
- [ ] Run → FAIL; implementieren; Run → PASS
- [ ] Commit

### Task 5: Verschlüsselte Zugangsdaten

**Files:**
- Create: `credentials/` (`crypto.py`, models `Credential(project, name, kind, ciphertext, key_id, created_by, updated_at)`, forms, views, templates), Migration
- Test: `tests/credentials/test_crypto.py`, `tests/credentials/test_views.py`

**Interfaces:**
- Consumes: `projects.permissions`, `audit.record.record`
- Produces: `credentials.crypto.encrypt(plaintext: bytes, *, aad: bytes) -> tuple[str, bytes]` (key_id, Nonce+Ciphertext), `decrypt(key_id: str, blob: bytes, *, aad: bytes) -> bytes`; Schlüssel aus `TACHYON_ENCRYPTION_KEYS` = `id1:base64(32 Byte),id2:…` (erster = aktiv, weitere nur zum Entschlüsseln); AAD = `f"credential:{pk}:{project_id}"`. `Credential.Kind` = `ssh_key`, `password`, `token`, `vault_password`. `Credential.set_secret(value: str)`, `Credential.reveal() -> str` (nur für spätere Läufe; kein View ruft es auf)

- [ ] Tests: Hin-und-zurück; anderer AAD → `InvalidTag`; manipulierte Bytes → Fehler; unbekannte key_id → `CredentialKeyError("Schlüssel <id> fehlt")`; Rotation (alter Schlüssel entschlüsselt, neuer verschlüsselt); Schlüssel falscher Länge → Start bricht ab; Formular: gespeichertes Geheimnis erscheint nie im HTML; leeres Feld beim Bearbeiten behält altes Geheimnis; Nur `edit`-Rolle darf anlegen; Audit-Eintrag ohne Geheimnis; SSH-Schlüssel wird auf Format geprüft (`-----BEGIN OPENSSH PRIVATE KEY-----` oder PEM), Passwort-geschützte SSH-Schlüssel werden abgelehnt mit Hinweis
- [ ] Run → FAIL; implementieren; Run → PASS
- [ ] Commit

### Task 6: Oberfläche, Logo, Sicherheitsheader

**Files:**
- Create: `ui/` (templates `base.html`, Navigation, Startseite, «Info» mit Name, Version, Autor icloudal), `static/` (eigenes CSS, `htmx.min.js` lokal mit SHA-384 im Commit vermerkt, Logo SVG + PNG + favicon), `docs/branding/make_logo.py`
- Test: `tests/ui/test_pages.py`, `tests/ui/test_headers.py`

**Interfaces:**
- Consumes: `tachyon.branding`
- Produces: Kontextprozessor `ui.context.branding` (`APP_NAME`, `APP_AUTHOR`, `APP_VERSION`)

- [ ] Tests: Startseite verlangt Anmeldung; «Info» zeigt «icloudal»; CSP-Header ohne `unsafe-inline` für Skripte und ohne fremde Hosts; keine externen URLs in Templates (`https://` außer in Info-Links); Logo-Dateien existieren; keine UI-Texte mit Punkt am Ende in Templates (Prüfung über `<h1>|<p>|<button>|<label>`-Inhalte)
- [ ] Run → FAIL; implementieren; Run → PASS
- [ ] Logo-Vorschau an den Nutzer senden
- [ ] Commit

### Task 7: Prüfskript und Abschluss

**Files:**
- Modify: `scripts/check.sh`, `README.md` (Start in Entwicklung, Prüfen)

- [ ] `scripts/check.sh` ausführen: Ruff ohne Befund, Bandit ohne High/Medium, pip-audit ohne bekannte Lücken, pytest grün, `check --deploy` grün
- [ ] Commit

## Self-Review
- Spec-Abdeckung 1a: lokale Anmeldung, Projekte, Rollen, Zugangsdaten verschlüsselt, Prüfprotokoll, Oberfläche/Logo/Autor – abgedeckt. Repos, Inventare, Vorlagen, Läufe, API, Benachrichtigungen, Helm → Pläne 1b–1d
