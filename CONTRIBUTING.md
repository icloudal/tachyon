# Contributing to Tachyon

Thank you for helping. This guide explains how to report problems, propose changes and send pull requests.

## Before you start

- Read the [Code of Conduct](CODE_OF_CONDUCT.md).
- Security problems go through [SECURITY.md](SECURITY.md), never through a public issue.
- For larger changes, open an issue first, so we can agree on the approach before you write code.

## Report a bug

Use the issue form **Bug report** and include:

1. Tachyon version (shown under **Info** and in the status bar), Python and ansible-core version
2. How you run Tachyon (WSL, development setup, k3s with Helm)
3. Steps to reproduce, what you expected and what happened
4. Relevant log lines or job output. **Remove passwords, tokens, keys and host names you do not want to share.**

## Set up a development environment

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
cp .env.example .env
docker compose -f compose.dev.yml --env-file .env up -d
set -a; . ./.env; set +a
python manage.py migrate
```

## Rules for code

- **Tests first.** Every change comes with tests (pytest and pytest-django). Bugs get a test that fails before the
  fix.
- **All checks green.** `scripts/check.sh` runs Ruff, Ruff format, Bandit, pip-audit and pytest. A pull request
  is only merged when it passes.
- **Interface changes** are also checked with `scripts/check_ui_clipping.py` (cut-off texts, several window sizes) and
  `scripts/check_button_contrast.py` against a running server. Both need Playwright.
- **Database and browser:** `scripts/check_upgrade.py` compares the data before and after an update,
  `scripts/check_browser.py` signs in and clicks through every page. CI runs both for each pull request.
- **Security before convenience.** No secrets in the database in plain text, in logs or in the repository. Do not
  switch off Ansible's safety features (for example host key checking). Never mount the Docker socket.
- **Language.** Everything is written in English: code, comments, file names, addresses, texts and documentation. UI texts
  are wrapped for translation (`{% translate %}` in templates, `gettext` in Python) and end without a period (a test
  checks this). Other languages only appear in `locale/` and in the catalog of the runner (`runner/i18n.py`).
- **Translations.** After changing texts run
  `python manage.py makemessages -l de -l es -l fr -l it -l pt_BR -l zh_Hans -l ja --no-location --ignore=.venv --ignore=tests`,
  translate the new entries in `locale/*/LC_MESSAGES/django.po` and run `python manage.py compilemessages`.
  A test fails if a language is incomplete or a placeholder such as `%(name)s` is missing.
- **No inline scripts or styles** in templates: the Content Security Policy forbids them. JavaScript goes into
  `static/js/`.
- **Dependencies** are pinned with hashes. Add new ones to `requirements.in` and regenerate `requirements.txt`
  with `pip-compile --generate-hashes` (pip-tools). Explain in the pull request why the dependency is needed.
- **Migrations** are part of the pull request. `python manage.py makemigrations --check` must report no changes.

## Pull requests

1. Fork the repository and create a branch from `main` (`feature/<topic>` or `fix/<topic>`). Nobody works on `main`
   directly, see [docs/operations/releasing.md](docs/operations/releasing.md).
2. Keep pull requests small and focused on one topic.
3. Fill in the pull request template: what changes, why, and how you tested it.
4. Add a line to the **Unreleased** section of [CHANGELOG.md](CHANGELOG.md) for every change users will notice.
5. By submitting a pull request you agree that your contribution is licensed under the
   [GNU AGPL-3.0](LICENSE), the license of this project.

## Questions

Open an issue with the label **question**.
