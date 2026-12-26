<p align="center">
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png"><img src="docs/assets/banner.png" alt="Tachyon: Ansible playbooks for teams. Isolated, auditable, secure" width="100%"></picture>
</p>

<p align="center">
  A self-hosted web app where a whole team runs Ansible playbooks from GitLab, Azure DevOps or any Git server.
</p>

<p align="center">
  <a href="https://icloudal.github.io/tachyon/"><b>Live demo</b></a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="examples/README.md">Examples</a> ·
  <a href="docs/guide/README.md">User guide</a> ·
  <a href="docs/operations/installation-k3s-debian13.md">Installation</a> ·
  <a href="docs/api.md">REST API</a>
</p>

<p align="center">
  <img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-0f6e7e">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-0f6e7e">
  <img alt="Django 5.2" src="https://img.shields.io/badge/django-5.2-0f6e7e">
  <img alt="ansible-core 2.22" src="https://img.shields.io/badge/ansible--core-2.22-0f6e7e">
</p>

<p align="center">
  <img src="docs/assets/hero-dashboard.png" alt="Dashboard with jobs, success rate, failures, projects, busiest hours, status history and duration" width="100%">
</p>

> [!NOTE]
> Tachyon is new (version 0.1). It is well tested automatically, but has little experience in production yet. Try it with
> servers you can afford to break. What is checked and what is missing for version 1.0: [security and maturity](docs/security.md).

## Why Tachyon

Known security holes are attacked within days of becoming public, and AI is making that time even shorter, warns the
[UK's National Cyber Security Centre](https://www.ncsc.gov.uk/news/ai-to-2027-threat-assessment). Patching now and then,
with scripts on one laptop, no longer keeps up. Tachyon turns patching and hardening into a routine for the whole team.

| You want to know or do | Tachyon |
|---|---|
| **Which servers are behind?** | One page with the last update and pending reboot of every host you patch with Tachyon |
| **Patch without surprises** | Check mode first, then server by server, inside a maintenance window, with an approval if you like |
| **Stay hardened** | Drift detection reports servers that no longer match your playbook |
| **Notice problems early** | Dashboards for all projects, alerts by e-mail, Teams, Slack or Mattermost |
| **Prove what happened** | An audit log that cannot be changed, and the exact commit of every job |
| **Keep the tool itself safe** | Mandatory second factor, encrypted credentials, an isolated container per job, daily check for vulnerable components |

Tachyon does not replace a firewall, a virus scanner or a backup of your servers. It runs your playbooks: what they do not
cover, it does not patch.

## See it in action

**Dashboards.** One overview for every day, and one for each team.

<img src="docs/assets/tachyon.gif" alt="Scrolling through the overview, then the dashboards for security, Windows and failures" width="100%">

**Your own layout.** Drag a widget, click a gap and choose what to show there.

<img src="docs/assets/edit-dashboard.gif" alt="Moving a widget and adding a chart in the gap" width="100%">

**Live output.** Follow a job line by line, then see the result per host.

<img src="docs/assets/live-job.gif" alt="A job installs patches on six hosts, the output appears live" width="100%">

## What it does

| | |
|---|---|
| **Jobs** | Live output with search and colored diffs, causes of failure on top, rerun on failed hosts only, comparison with the last successful run |
| **Job templates** | A playbook or a single role with inventory and credentials. Playbooks, roles, tags and hosts are offered from your repository |
| **Inventories** | Typed in, from a file in Git, or live from Proxmox VE and Azure |
| **Windows and Linux** | SSH and WinRM. The form only shows the fields that fit the target system |
| **Workflows** | Several job templates in a row, with an approval by a second person in between |
| **Schedules** | Calendar by week and month, maintenance windows, and drift detection for servers that no longer match the playbook |
| **Dashboards** | More than 50 widgets, shared with a project or team, with alerts and a view for wall displays |
| **Kanban board** | Tasks and improvements per project. A failed job becomes a card with one click |
| **Backups** | Encrypted, every night, with copies to S3, Cloudflare R2, Azure, SFTP or SMB |
| **Teams and roles** | Viewer, Operator, Maintainer and Owner per project, also from groups in Entra ID, Keycloak or LDAP |
| **Integrations** | REST API, webhooks from GitLab and Azure DevOps, messages to Teams, Slack, Mattermost and e-mail, secrets from Vault, OpenBao or Azure Key Vault |

English, German, Spanish, French, Italian, Portuguese, Chinese and Japanese. Light and dark, on desktop, tablet and phone.

<p align="center">
  <img src="docs/assets/hero-job.png" alt="A failed job: cause of the failure, result per host and output" width="49%">
  <img src="docs/assets/hero-workflow.png" alt="Workflow with check, approval, apply and a step after a failure" width="49%">
  <img src="docs/assets/hero-calendar.png" alt="Schedules as a week calendar" width="49%">
  <img src="docs/assets/board-kanban.png" alt="Kanban board with ideas, to do, in progress and done" width="49%">
  <img src="docs/assets/hero-repository.png" alt="Repository with files, checks and findings of ansible-lint" width="49%">
  <img src="docs/assets/board-network.png" alt="Dashboard in dark mode" width="49%">
  <img src="docs/assets/backups.png" alt="Backups with copies on six external targets" width="49%">
  <picture><source media="(prefers-color-scheme: light)" srcset="docs/assets/login-light.png"><img src="docs/assets/login.png" alt="Sign-in page, light or dark like the system" width="49%"></picture>
</p>

## Quick start

To try Tachyon on your own computer. This setup is **only for testing** and can only be reached from the same computer.

**Windows**

1. Install Debian in PowerShell: `wsl --install -d Debian`
2. Clone or download this repository to a folder in Windows.
3. In the Debian window, start the script from this folder:

```bash
bash /mnt/c/Users/<name>/Downloads/Tachyon/scripts/wsl-update-and-start.sh
```

Open <http://localhost:8000>. From then on, the command `tachyon` is enough.

**Linux** (Debian 13)

```bash
git clone https://github.com/icloudal/tachyon.git ~/tachyon
bash ~/tachyon/scripts/wsl-start.sh
```

Next: the [examples](examples/README.md). The first job needs no server.

## Documentation

| You want to | Read |
|---|---|
| **Try something right away** | [Examples](examples/README.md): eight job templates for Linux and Windows to import |
| **Run your own playbooks** | [Your first job](docs/guide/first-job.md) |
| **Know what a page is for** | [Every page at a glance](docs/guide/pages.md) |
| **Connect Git, servers and passwords** | [Repositories, credentials, inventories, environments](docs/guide/sources.md) |
| **Run jobs automatically** | [Schedules, notifications and webhooks](docs/guide/automation.md) |
| **Understand an error** | [When a job fails](docs/guide/troubleshooting.md) |
| **Use it from a script or pipeline** | [REST API](docs/api.md) |
| **Know how it works inside** | [Architecture](docs/architecture.md) |

Everything else is in the [user guide](docs/guide/README.md).

## Installation for a team

Tachyon runs on **k3s** and is installed with a Helm chart. One server with 4 CPU cores and 8 GB of memory is enough.

1. [Installation on Debian 13](docs/operations/installation-k3s-debian13.md), also behind your own reverse proxy
2. [Configuration](docs/operations/configuration.md): e-mail, single sign-on, Active Directory, monitoring
3. [Backups, retention and logs](docs/operations/backups.md): what is saved, for how long, and how to restore

To practice on your own computer first: [learning lab in WSL](docs/operations/k3s-lab-wsl.md).

## Contributing

Bug reports, ideas and pull requests are welcome: [CONTRIBUTING.md](CONTRIBUTING.md). Please report vulnerabilities
privately, see [SECURITY.md](SECURITY.md). Notes on [accessibility](ACCESSIBILITY.md). Changes are listed in the [changelog](CHANGELOG.md).

## License

Copyright (C) 2026 icloudal. [GNU AGPL-3.0](LICENSE): if you offer a modified version as a network service, you must offer
its source code to the users. [htmx](https://htmx.org) is included under its own license.

Ansible is a registered trademark of Red Hat, Inc. Tachyon is an independent project, not affiliated with Red Hat.
