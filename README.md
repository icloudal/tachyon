<p align="center">
  <img src="docs/assets/banner.png" alt="Tachyon: Ansible playbooks for teams. Isolated, auditable, secure" width="100%">
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#features">Features</a> ·
  <a href="#secure-sign-in-with-yubikey-or-authenticator-app">Secure sign-in</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#security">Security</a> ·
  <a href="#rest-api">REST API</a> ·
  <a href="#deployment">Deployment</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  A self-hosted web app where a whole team runs Ansible playbooks from GitLab, Azure DevOps or any Git server.<br>
  Every job runs in its own container on a pinned commit, and every action ends up in an append-only audit log.
</p>

<p align="center">
  <img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-0f6e7e">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-0f6e7e">
  <img alt="Django 5.2" src="https://img.shields.io/badge/django-5.2-0f6e7e">
  <img alt="ansible-core 2.22" src="https://img.shields.io/badge/ansible--core-2.22-0f6e7e">
  <img alt="Runs on k3s" src="https://img.shields.io/badge/runs%20on-k3s-0f6e7e">
  <img alt="Tests: 1281" src="https://img.shields.io/badge/tests-1281-1a7f37">
  <img alt="MFA: TOTP and FIDO2" src="https://img.shields.io/badge/MFA-TOTP%20%7C%20FIDO2%20%7C%20YubiKey-0f6e7e">
  <img alt="8 languages" src="https://img.shields.io/badge/languages-8-0f6e7e">
</p>

<p align="center">
  <img src="docs/assets/hero-dashboard.png" alt="Dashboard with 12 000 jobs in 30 days: errors, duration, success rate, jobs per day by status, hosts with the most errors, status history per job template and jobs per project" width="100%">
</p>

<p align="center">
  <a href="https://icloudal.github.io/tachyon/"><b>Open the live demo</b></a><br>
  Click through the interface with sample data (3,000 hosts, 58,000 jobs). Nothing is executed or saved.
</p>

> [!NOTE]
> Tachyon is in active development (version 0.1). The interface is available in English, German, Spanish,
> French, Italian, Portuguese (Brazil), Chinese (Simplified) and Japanese. All items of the
> [roadmap](#roadmap) are implemented; what is still missing is experience in production, see
> [Known limits](#known-limits). The screenshots show sample data.

## Why Tachyon

Running Ansible from a laptop does not scale to a team: nobody knows who changed what, secrets end up in shell
history, and a broken run on one machine looks different on the next. Tachyon puts playbooks behind a web
interface with a clear set of rules:

- **Isolated runs.** Each job gets a fresh container (a Kubernetes Job on k3s) with no root, a read-only root
  file system, no capabilities and a network policy. Jobs cannot reach the database, Redis or the Kubernetes API.
- **Reproducible runs.** The repository is cloned on a fixed commit, and the commit is stored with the job.
- **Secrets stay secret.** Credentials are encrypted with AES-256-GCM, are never shown again, and are masked in
  the job output. Plaintext secrets in variables are rejected before a job can start.
- **Made for beginners as well.** Help texts on every field, a check mode run (`--check --diff`) next to every
  apply, and hints for common errors such as unreachable hosts.

## Features

<table>
<tr><td width="50%" valign="top">

**Projects and roles**<br>
Owner, Maintainer, Operator and Viewer per project, directly or through teams synchronised from Entra ID, Keycloak or LDAP groups. Outsiders get a 404.

</td><td width="50%" valign="top">

**Repositories**<br>
GitLab, Azure DevOps or any Git server over HTTPS (token) or SSH (deploy key, pinned host keys), with submodules and Git LFS if needed. ansible-lint checks a repository in an isolated job. Browse files and see before the first job which roles would not be found.

</td></tr>
<tr><td width="50%" valign="top">

**Inventories**<br>
Static (INI or YAML), a file from the repository with `group_vars` and `host_vars`, dynamic from Proxmox VE and Azure, queried at the start of every job, or several of them combined. SSH host keys are scanned and trusted per host.

</td><td width="50%" valign="top">

**Environments**<br>
Shared variables and environment variables per stage, for example a proxy or NTP servers. Security-relevant names such as `LD_PRELOAD` are blocked.

</td></tr>
<tr><td width="50%" valign="top">

**Job templates**<br>
Playbook or a single role, inventory, credentials, limit, tags, become, forks and a timeout. Playbooks, roles, tags, groups and hosts are offered from the repository and the inventory.

</td><td width="50%" valign="top">

**Collections and roles**<br>
`requirements.yml` from the repository is installed before every job, from Galaxy, Red Hat Automation Hub or your own server with a token.

</td></tr>
<tr><td width="50%" valign="top">

**Surveys**<br>
Ask for values before a job starts (choice, text, number, password) and optionally for limit, tags or inventory.

</td><td width="50%" valign="top">

**Ad hoc commands**<br>
Run a single module such as `ping`, `service` or `apt` without a playbook. Allowed modules are configurable, every command is logged.

</td></tr>
<tr><td width="50%" valign="top">

**Jobs**<br>
If a job fails, the page first says what went wrong: task, hosts, message and a hint. Live output over WebSocket with search, a filter for changed and failed lines, full-window view, cancel and rerun, and the commit that ran. The job list has a search and saved filters.

</td><td width="50%" valign="top">

**Hosts**<br>
Every host with the result of its last job, problems first, and its history across all jobs.

</td></tr>
<tr><td width="50%" valign="top">

**Workflows with approval**<br>
Job templates and approvals in a fixed order, for example check, approval, apply. Four-eyes principle and a deadline per approval.

</td><td width="50%" valign="top">

**Schedules and drift**<br>
Start job templates by cron expression. A nightly check run shows hosts whose state no longer matches the playbook. Blocked periods and maintenance windows define when Apply may start. See [Drift detection](#drift-detection).

</td></tr>
<tr><td width="50%" valign="top">

**Dashboards**<br>
Personal or shared with a project or team, as tabs, from a template or your own, with widgets you move and resize with the mouse, a chart builder with preview and colours, and a slideshow, also in full screen for wall displays. A click on a chart opens the jobs behind it, every chart exports as CSV, and dashboards can be passed on as JSON files.

</td><td width="50%" valign="top">

**Alerts and comparison**<br>
A message when the success rate, errors or the duration cross a limit, and again when they recover. Compare a job with the last successful one: settings, hosts and tasks.

</td></tr>
<tr><td width="50%" valign="top">

**Sign-in**<br>
Mandatory two-factor authentication with security keys (FIDO2) or authenticator apps, single sign-on via OpenID Connect, LDAP and Active Directory. See [Secure sign-in](#secure-sign-in-with-yubikey-or-authenticator-app).

</td><td width="50%" valign="top">

**Credentials and secrets**<br>
Encrypted in Tachyon or read at job start from HashiCorp Vault, OpenBao or Azure Key Vault. Secrets are masked in the output.

</td></tr>
<tr><td width="50%" valign="top">

**Notifications**<br>
E-mail, Microsoft Teams, Slack, Mattermost or webhook per project for failed jobs, drift, alerts, approvals and optionally every start or success, in the language of the channel.

</td><td width="50%" valign="top">

**REST API**<br>
Start and follow jobs and workflows with personal API tokens, or let a push or merge in GitLab or Azure DevOps start them via webhook. See [REST API](#rest-api).

</td></tr>
<tr><td width="50%" valign="top">

**Audit log**<br>
Who did what and when, filtered by action, user, project and date. Export as CSV or JSON Lines for a SIEM.

</td><td width="50%" valign="top">

**Operations**<br>
Settings such as SMTP, single sign-on and LDAP in the browser, encrypted backups, a vulnerability scan of the installed components and a Helm chart for k3s.

</td></tr>
</table>

<p align="center">
  <img src="docs/assets/hero-job.png" alt="Job view with the reason of the failure on top, the result per host and the output" width="100%">
</p>

### See what is in a repository

The folder icon in the list of repositories shows the branch the way a job will use it: files, playbooks and roles,
dependencies, inventories and the search paths of Ansible. **Check** reports roles that will not be found and
settings in `ansible.cfg` that have no effect. Nothing from the repository is executed.

<p align="center">
  <img src="docs/assets/hero-repository.png" alt="Repository view with file tree, check, a finding of ansible-lint, dependencies, roles and inventories" width="100%">
</p>

### Run a single task file of a role

Many teams keep audits or one-off tasks as extra task files inside a role. Ansible cannot run such a file
directly, because it is not a playbook. In Tachyon you choose **Run a role** as the type of the job template,
pick the role and the task file, and Tachyon builds a minimal play with `include_role` and `tasks_from` inside the
temporary clone. Your repository stays untouched, and the role's `defaults`, `vars`, `group_vars` and `host_vars`
apply as in a normal run. Tachyon reads the available roles and task files as soon as a repository is chosen. If you
enter a task file such as `roles/firewall/tasks/audit.yml` as playbook by mistake, the form tells you which role
and task file to choose instead.

<p align="center">
  <img src="docs/assets/template-role.png" alt="Job template form with the option to run the task file audit of the role firewall" width="100%">
</p>

Limit, tags and skip tags are chosen in a dialog with a filter, which stays usable with hundreds of hosts:

<p align="center">
  <img src="docs/assets/hero-picker.png" alt="Dialog to choose groups and hosts of the inventory for the limit" width="100%">
</p>

### Drift detection

Someone changed a firewall rule by hand, a package was updated outside Ansible: the servers no longer match the
playbook. Create a **schedule** for the job template in **check mode** (for example `0 3 * * 1-5`, Monday to
Friday at 03:00). Ansible then only reports what it *would* change, and every host with `changed` in that run has
drifted. The **Drift** page lists the latest check per job template with the affected hosts, and the navigation
shows how many job templates currently have drift. Run the template with **Apply** to bring the hosts back.

- Cron with five fields (minute, hour, day, month, weekday) in the time zone of Tachyon.
- A schedule never starts a second job while its last one is still queued or running, and missed times (for
  example while the worker was down) are not repeated.
- Templates with plaintext secrets are skipped and the reason goes to the audit log.
- Scheduled jobs appear with "Schedule" as starter; the REST API returns `drift_hosts` for every job.

### Notifications

Under **Project › Notifications** you add channels:

- **Microsoft Teams:** in the channel choose **Workflows › Post to a channel when a webhook request is received**
  and paste the URL. Tachyon posts an Adaptive Card with status, hosts, drift hosts and a link to the job. Office
  365 connectors are retired, so Tachyon only supports the Workflows webhook.
- **E-mail:** any SMTP server with STARTTLS or TLS (`TACHYON_SMTP_*`, see the operations guide).

Slack, Mattermost and a signed JSON webhook work the same way. Each channel chooses its events and its language, and has a
**Send test message** button. Webhook URLs are stored encrypted. **Alerts** on the same page watch a number, for example
«success rate below 90 % in the last 24 hours», and use the same channels.

## Secure sign-in with YubiKey or authenticator app

Tachyon can change hundreds of servers with one click, so a stolen password must never be enough to get in.
A second factor is **mandatory for every account**. Every person chooses one or more of these:

| Factor | What you need | Why use it |
|---|---|---|
| **Security key** (FIDO2/WebAuthn) | Any FIDO2 key, for example YubiKey 5 or Google Titan, over USB or NFC | Phishing-resistant: the key signs only for the real Tachyon address, so a fake login page gets nothing usable. No codes to type, just touch the key |
| **Authenticator app** (TOTP, RFC 6238) | Microsoft Authenticator, Google Authenticator, Aegis, 2FAS or any TOTP app | Works on every phone, no hardware needed. Each code is valid for 30 seconds and can only be used once |
| **Recovery codes** | 10 one-time codes, downloaded or printed at setup | Your way back in if the phone is lost or the key is broken |

<p align="center">
  <img src="docs/assets/hero-verify.png" alt="Second sign-in step: use security key or enter a TOTP code" width="49%">
  <img src="docs/assets/hero-security.png" alt="Security page with an authenticator app, two YubiKeys and recovery codes" width="49%">
</p>

- **Register two security keys** (for example a YubiKey on your key ring and a second one in a safe) and you never
  depend on a phone.
- Secrets are stored encrypted (AES-256-GCM), recovery codes only as hashes. Each TOTP code works once, and failed
  second-factor attempts count towards the same lockout as wrong passwords.
- An administrator can reset the factors of a person who lost everything; the person then registers again at the
  next sign-in, and the reset is written to the audit log.
- Security keys need HTTPS (or `localhost` for testing). Set `TACHYON_WEBAUTHN_ORIGINS` to the address people use.

## Languages

The interface follows the browser language and can be switched at any time in the footer; the choice is saved
in the user profile and applies on every device.

English · Deutsch · Español · Français · Italiano · Português (Brasil) · 中文（简体） · 日本語

Translations live in `locale/<language>/LC_MESSAGES/django.po`. Corrections and new languages are welcome, see
[CONTRIBUTING.md](CONTRIBUTING.md). Messages of Tachyon in the job output use the language of the person who started
the job (`runner/i18n.py`). Output of Ansible itself and stored data such as names of templates are not translated.

## REST API

Every job you can start in the browser can also be started by a pipeline. Create a token under
**Account › API tokens**; it has your rights in each project and is shown only once.

```bash
curl -X POST -H "Authorization: Bearer $TACHYON_TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "check"}' https://tachyon.example.org/api/v1/projects/infrastructure/templates/3/runs
```

All endpoints, error codes and ready-to-use examples for GitLab CI and Azure DevOps are in
[docs/api.md](docs/api.md).

## Quick start

Try Tachyon on your own computer with WSL (Windows) or any Linux with Python 3.13. This setup runs jobs as local
processes and is **only meant for testing**: it listens on `127.0.0.1` only.

**Windows (WSL)**

```powershell
wsl --install -d Debian
```

Then, in the Debian window (replace `<name>` with your Windows user name and adjust the path to where you cloned
Tachyon):

```bash
bash /mnt/c/Users/<name>/Downloads/Tachyon/scripts/wsl-update-and-start.sh
```

The script copies the current state into `~/tachyon` and creates the command `tachyon`. Next time, `tachyon` is
enough. Open <http://localhost:8000> in your browser.

**Linux (development)**

```bash
git clone https://github.com/icloudal/tachyon.git && cd tachyon
python3.13 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
cp .env.example .env              # fill in the values, the commands to generate them are in the file
docker compose -f compose.dev.yml --env-file .env up -d   # PostgreSQL and Redis on 127.0.0.1
set -a; . ./.env; set +a
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Use <http://localhost:8000> and not `127.0.0.1`: browsers allow security keys (WebAuthn) on `localhost`, but
not on IP addresses.

## Deployment

Where a job runs: in development (`TACHYON_EXECUTOR=local`) on your own PC in a temporary folder, in production
(`kubernetes`) in its own pod. Components, the path of a job and the data model with diagrams:
[`docs/architecture.md`](docs/architecture.md).

Production runs on **k3s** with the Helm chart in [`deploy/helm/tachyon`](deploy/helm/tachyon). Each job becomes
a Kubernetes Job in its own namespace. The step-by-step guide for a single Debian 13 server (k3s, Helm,
cert-manager, firewall, backups) is in
[`docs/operations/installation-k3s-debian13.md`](docs/operations/installation-k3s-debian13.md)
([German version](docs/betrieb/installation-k3s-debian13.md)).
To learn how the pieces fit together first, there is a hands-on lab for k3s in WSL on your own PC (in German):
[`docs/operations/k3s-lab-wsl.md`](docs/operations/k3s-lab-wsl.md).

Prebuilt images for every release are published to the GitHub Container Registry as
`ghcr.io/icloudal/tachyon` and `ghcr.io/icloudal/tachyon-runner`, built by GitHub Actions with provenance
attestations and an SBOM.

| Component | Role |
|---|---|
| `web` | Django (ASGI) with HTMX, behind Traefik with Let's Encrypt |
| `worker` | Celery: Git clones, starting jobs, backups, scans |
| Job pods | One per job, namespace `tachyon-runs`, resource limits and a deadline |
| `db` | PostgreSQL with encrypted backups |
| `redis` | Queue and cache |

Recommended server size: 4 CPU and 8 GB RAM for a team. With 4 GB, limit the number of parallel jobs.

### Configuration

All settings come from environment variables; see [`.env.example`](.env.example). Without `TACHYON_ENV`,
Tachyon starts in production mode and refuses to start if a secret is missing.

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Django secret key |
| `TACHYON_ENCRYPTION_KEYS` | `id:base64(32 bytes)`, comma separated. The first key encrypts, the others only decrypt (rotation) |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` | PostgreSQL |
| `TACHYON_REDIS_URL` | Redis, required in production |
| `TACHYON_EXECUTOR` | `kubernetes` in production, `local` only for development |
| `TACHYON_ALLOWED_HOSTS`, `TACHYON_CSRF_TRUSTED_ORIGINS` | Host names and origins (https) of the installation |
| `TACHYON_TRUSTED_PROXIES` | Reverse proxies allowed to set the client IP |
| `TACHYON_GIT_ALLOWED_HOSTS` | Optional allow list of Git hosts, for example `gitlab.example.org,dev.azure.com` |
| `TACHYON_WEBAUTHN_ORIGINS`, `TACHYON_WEBAUTHN_RP_ID` | Security keys; never derived from the Host header |

## Security

Security comes before convenience. The most important rules:

- **Credentials:** AES-256-GCM, keys only from `TACHYON_ENCRYPTION_KEYS`, bound to the record, never displayed.
- **Audit log:** append-only. Updates and deletes are blocked in the app and by a database trigger.
- **Jobs:** no Docker socket anywhere, host key checking always on, environment variables of an environment can
  never override Tachyon's own settings.
- **Secrets in variables:** plaintext secrets in extra vars or environments are rejected, unencrypted vault files
  stop the job, and vault values are masked in the output.
- **Web:** strict Content Security Policy without inline scripts, HSTS, secure cookies, Argon2 password hashes.
- **Supply chain:** dependencies pinned with hashes, checked with `pip-audit`; code checked with Ruff and Bandit.

### Single sign-on (OpenID Connect)

Teams with Microsoft Entra ID, Keycloak or GitLab can sign in with their existing account. Tachyon uses the
authorization code flow with PKCE and a nonce and verifies the ID token. For OIDC accounts the provider enforces
the second factor (for example Conditional Access), local accounts keep the Tachyon factor. Accounts can be
created at the first sign-in, limited to your e-mail domains, and an existing local account is never taken over.
Setup per provider: [operations guide](docs/operations/installation-k3s-debian13.md).

**LDAP and Active Directory:** people sign in with their directory account on the normal login page and then
confirm their Tachyon second factor, like local accounts. Only `ldaps://` or STARTTLS, optionally limited to one
group (nested groups in AD).

Found a vulnerability? Please follow [SECURITY.md](SECURITY.md) and do not open a public issue.

## Roadmap

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/roadmap-dark.png">
  <img src="docs/assets/roadmap.png" alt="Roadmap: 32 of 32 items shipped. Stage 1: 14 of 14, stage 2: 8 of 8, stage 3: 10 of 10" width="100%">
</picture>

- **Stage 1, core:** projects, repositories, inventories, credentials, job templates, live output, audit log,
  REST API, notifications and the Helm chart. Complete.
- **Stage 2, enterprise sign-in and secrets:** two-factor authentication, OIDC, LDAP/AD, external secrets, the
  audit log export and runner profiles per project. Complete.
- **Stage 3, governance and scale:** workflows with approval and conditions, schedules, drift detection, webhooks
  from GitLab and Azure DevOps, teams from identity provider groups, launch options and concurrency control,
  Prometheus metrics, host facts and a mandatory check run before apply are done; also custom credential types and
  provisioning callbacks. Complete.

### Known limits

- At most five SSH keys per job. SSH tries them in turn, a key cannot be assigned to one host. Different users per
  host work with `ansible_user` in the inventory or `host_vars`.
- Git submodules must be on the same Git server as the repository.
- Only the `ansible.cfg` in the top folder is read, and paths outside the repository are ignored.
- The repository view reads up to 5000 files and 6 MB of text; larger repositories are shown shortened. Jobs are
  not affected.
- Measured on 2 CPU cores with local test hosts, without Kubernetes: 60 jobs with 8 workers in 42 s, one job with
  1000 hosts in 36 s (Ansible alone 34 s) and with 5000 hosts in 218 s. Real hosts over SSH take longer.
- Tested in Chrome only so far.
- Measured with 100 000 stored jobs and 1 million host results: the overview takes about 0.6 s, the slowest
  chart 1.3 s (5000 hosts, 90 days).

## Development

```bash
scripts/check.sh   # Ruff, Ruff format, Bandit, pip-audit and pytest (including manage.py check --deploy)
```

Two more checks need a running server and Playwright, best before a release:

```bash
python scripts/check_button_contrast.py   # contrast of all buttons, light and dark (WCAG AA)
python scripts/check_ui_clipping.py       # clipped tooltips and texts at four window sizes
python scripts/build_demo.py site         # static live demo with sample data, see docs/operations/live-demo.md
```

`.github/workflows/k3s.yml` installs Tachyon in a real k3s on every push to `main`: it builds both images, installs the
Helm chart, runs a job in its own pod, restores a backup and checks that job pods cannot reach the database.

GitHub Actions runs the same checks as `check.sh` on every push and pull request (`.github/workflows/ci.yml`). A tag such as
`v0.2.0` builds and publishes both container images (`.github/workflows/release.yml`). `demo.yml` rebuilds the live demo.

Tests are written first (pytest and pytest-django) and run against PostgreSQL. Code comments and the source
language of the interface are German; all other languages come from `locale/`. See [CONTRIBUTING.md](CONTRIBUTING.md).

```
accounts/      sign-in, users, lockout               playbooks/     job templates, launch options
api/           REST API and API tokens               projects/      projects and roles
audit/         audit log, export                     repos/         Git repositories
backups/       encrypted database backups            runner/        job.py: one Ansible run
components/    vulnerability scan (OSV)              runs/          jobs, executors, requirements cache
credentials/   encrypted credentials                 schedules/     schedules, drift detection
dashboards/    widgets, chart builder, alerts        secretstores/  Vault, OpenBao, Azure Key Vault
deploy/        Dockerfiles, Helm chart               sso/           OpenID Connect, LDAP/AD
environments/  variables per stage                   systemconfig/  settings editable in the interface
hosts/         result and facts per host             teams/         teams, identity provider groups
inventories/   static, repository, Proxmox, Azure    ui/            layout, overview, first steps, help
locale/        translations (.po and .mo)            webhooks/      incoming GitLab and Azure DevOps
mfa/           TOTP, security keys, codes            workflows/     steps, approvals, conditions
notifications/ e-mail, Teams, Slack, webhooks
```

## Changelog

All notable changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Contributing

Bug reports, ideas and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md) first. Accessibility notes are in [ACCESSIBILITY.md](ACCESSIBILITY.md).

## License

Copyright (C) 2026 icloudal

Tachyon is free software: you can redistribute it and/or modify it under the terms of the
[GNU Affero General Public License version 3](LICENSE). If you run a modified version of Tachyon as a network
service, you must offer its source code to its users.

Third-party code: [htmx](https://htmx.org) is included in `static/vendor` under its own license
(`static/vendor/htmx-LICENSE.txt`).

Ansible is a registered trademark of Red Hat, Inc. Tachyon is an independent project and is not affiliated with
or endorsed by Red Hat.
