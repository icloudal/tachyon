# Changelog

Notable changes for users of Tachyon. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), the
version numbers follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-27

First public version.

### Added

- **Jobs:** job templates for playbooks and single roles, with the tags and host order of the chosen playbook, check mode and apply, live output with search and colored diffs,
  causes of failure, rerun on failed hosts, comparison of two jobs, surveys, ad hoc commands
- **Repositories:** any Git server over HTTPS or SSH, submodules and Git LFS, a view of playbooks and roles with checks,
  ansible-lint, collections and roles from `requirements.yml`
- **Inventories:** static, from a repository, from Proxmox VE and Azure, combined; scan of SSH host keys
- **Windows:** credentials for WinRM, target system per job template, a warning for roles that do not fit
- **Automation:** schedules without cron syntax and with a calendar by week and month, maintenance windows, drift detection, workflows
  with approval, webhooks from GitLab and Azure DevOps, provisioning callback, REST API
- **Overview:** a start page and an own symbol or picture for every project, copying entries to another project, dashboards with widgets and a project filter, chart builder, sharing, alerts and wall display; hosts with history and facts;
  Kanban board per project; global search
- **Notifications:** e-mail, Microsoft Teams, Slack, Mattermost, webhook and browser
- **Access:** projects with four roles, teams, single sign-on (OpenID Connect), LDAP and Active Directory, mandatory second
  factor with authenticator app or security key, API tokens
- **Secrets:** encrypted storage, HashiCorp Vault, OpenBao and Azure Key Vault, custom credential types
- **Operation:** Helm chart for k3s, settings in the browser, encrypted backups with restore and copies to
  S3, Cloudflare R2, Azure, SFTP and SMB, audit log with export,
  check of installed components for vulnerabilities, Prometheus metrics, runner profiles
- **Updates:** last update, pending reboots and outdated hosts per project; hints about duplicate code and unused files in a
  repository; job templates as a file from one project to another
- **Interface:** a short menu with the pages of each area as tabs, eight languages, light and dark, for desktop, tablet and phone, usable by keyboard
- **Examples:** eight playbooks for Linux and Windows with job templates to import. The first one needs no server
- **Documentation:** user guide with every page and every field, installation, configuration with example values, architecture,
  REST API and a live demo

### Changed

- **Addresses are English**, for example `/login` and `/projects/<name>/jobs/`. Update bookmarks and, for OpenID Connect, the
  redirect address at the provider: `/login/oidc/callback`. Webhook and callback addresses stay the same
- **English is the source language.** The other languages are translations in `locale/`
- **Sign-in page:** a new button that stays at the same place in both steps
- **Charts:** the layers of an area chart have a clear line and a gradient, so thin layers stay visible; the area, line or piece below the mouse stands out and the others fade, as with the legend

### Fixed

- A long job no longer holds up schedules, notifications, alerts and the expiry of approvals: they have their own worker, `tachyon-tasks`
- Waiting jobs that were lost when Redis restarted are queued again
- Cut or overlapping texts in medium-sized windows, on tablets and on narrow phones
- Search and time fields show the keyboard focus
- The help for **Create accounts on first sign-in** and for the encryption of the mail server described a case that does not work

[Unreleased]: https://github.com/icloudal/tachyon/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/icloudal/tachyon/releases/tag/v0.1.0
