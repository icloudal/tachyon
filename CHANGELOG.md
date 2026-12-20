# Changelog

All notable changes to Tachyon are documented in this file.

The format is based on [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and this project follows
[Semantic Versioning](https://semver.org/). Tachyon has no published release yet; everything below is in
**Unreleased** until the first tag (`v0.1.0`) is pushed.

## [Unreleased]

### Added

- **Workflow steps with conditions:** a step runs when everything succeeded so far (default), only after a failure
  (e.g. rollback) or always (e.g. clean-up, notification).
- **Concurrent jobs per template** can be switched off: a new job then waits until the running one has finished; the
  job page says which job it waits for.
- **More options when launching a job:** a job template can ask for extra variables (YAML), the environment and
  execution options (verbosity, forks, diff, become, time limit). Maintainers and owners get **Launch with options**
  and may change everything for a single job; operators only what the template asks for. Reruns and the API keep
  the same values. The launch form is split into sections (target, tags, variables, execution, questions).
- **First steps for new accounts:** a checklist on the overview recognises what is already set up (second factor,
  project, repository, credential, inventory, job template, first job, notification) and links to the next step;
  it can be hidden.
- **Help page** (System › Help): how a job comes about, terms, and what each project role may do.
- **Facts per host:** with **Store facts** in a job template, the facts from `gather_facts` are shown on the host page
  (summary and full JSON) and returned by the API (`/host-facts`).
- **Prometheus metrics** under `/metrics` (bearer token, off until set): running and queued jobs, finished jobs per
  project and status, job durations, waiting approvals.
- **Cache for requirements.yml:** collections and roles are installed once per project and reused (24 hours by
  default, configurable in the settings). Each entry is verified by its SHA-256 checksum on every use; a modified
  entry is installed again. Helm: PVC `tachyon-runner-cache` in the jobs namespace (`runs.requirementsCache`).
- **Notifications to Slack, Mattermost and any JSON webhook**, and two new events: job started and approval needed.
- **Rerun only the failed hosts** of a job (failed and unreachable), and **download the job output** as a text file.
- **YAML check while typing** for extra variables, environment variables, surveys and YAML inventories: same rules as
  on saving, line and column for syntax errors (click jumps to the line), hint for duplicate keys.
- **Teams:** one role per project for all members. Members by hand or synchronised at each sign-in from a group in
  Entra ID, Keycloak (OIDC claim `groups`, configurable) or LDAP/AD (`memberOf`). The highest role from direct
  membership and teams counts. Project pages list the teams with access.
- Failed jobs can be marked as read on the jobs page; the counter in the navigation disappears until the next failure (per person).
- **Webhooks from GitLab and Azure DevOps:** a push or a merged merge/pull request (optionally per branch) starts
  a job template or a workflow. Secret stored only as SHA-256 and shown once, constant-time comparison, body limit
  1 MB, the last 50 calls per webhook with their result, audit log entry for every start.
- **Settings in the browser** (Administration › Settings): SMTP with a test e-mail, OIDC, LDAP/AD with CA
  certificate upload, job limits, backups and allowed targets, effective without a restart. A variable on the server
  wins and locks the field; secrets are encrypted; changes need a sign-in within the last 15 minutes and are logged.
- Navigation groups open like an accordion: only the group of the current page is open. The icon-only navigation shows every icon and never expands; it scrolls by itself if needed.
- `docs/architecture.md`: where jobs run, components, the path of a job and the data model as diagrams.
- Button to copy the entire job output, including lines hidden by the filter.
- **Audit log in the browser:** administrators see all entries, owners those of their project. Filter by action,
  user, project and date; export as CSV (safe against formulas in Excel) or JSON Lines for a SIEM. Exports are
  logged themselves.
- **Copy job templates** with all settings (without schedules and jobs) and **labels** to filter the list.
- **Galaxy / Automation Hub token:** new credential kind (server URL, optional SSO URL, token), chosen per job
  template. Used only by `ansible-galaxy` for `requirements.yml`, never visible to the playbook, masked in the output.
- **Dynamic inventories for Proxmox VE and Azure:** the plugins `community.proxmox.proxmox` and
  `azure.azcollection.azure_rm` read the hosts at the start of every job. New credential kinds Proxmox API token and
  Azure service principal; the plugin configuration may not contain credentials or lookups. If the source cannot be
  read, the job fails instead of running against no hosts. The runner image contains both collections (Azure adds
  about 800 MB, build argument `WITH_AZURE=false` leaves it out). Job pods may reach port 8006 by default.
- **Workflows with approval:** job templates and approval steps in a fixed order (for example check mode, approval,
  apply), with stop or continue on failure per step. Maintainers and owners approve, never the person who started
  the workflow (four eyes); approvals expire after a deadline (default 24 hours). Cancel stops the running job.
  Badge in the navigation for open approvals. REST API to list, start and follow workflows; approving only in the
  browser.
- **Hosts:** a new page per project lists every host a job has run on with the result of its last job (failed and
  unreachable first, filter and search), and the history of one host across all jobs. Job pages show a table with
  the result per host. Existing jobs are added by the migration. REST API: `GET /api/v1/projects/{slug}/hosts`.
- **Ad hoc commands:** run one Ansible module on hosts without a playbook, with inventory, host pattern, SSH key,
  become, check mode and rerun. Only maintainers and owners; modules from `TACHYON_ADHOC_MODULES`; arguments
  without Jinja; every command is written to the audit log.
- **Collections and roles from `requirements.yml`:** before every job, Tachyon installs `collections/requirements.yml`,
  `roles/requirements.yml` and `requirements.yml` from the repository with `ansible-galaxy` into the job's own work
  folder (can be switched off per job template). A private Galaxy server without login can be set through an
  Environment (`ANSIBLE_GALAXY_SERVER_LIST` and related variables); server tokens are not supported yet.
- **Surveys and prompts at launch:** job templates can ask questions before a job starts (text, number, choice,
  multiple choice, password, yes/no) and let people choose limit, tags or inventory. Answers become variables,
  marked as unsafe so Ansible never evaluates Jinja in them. Password answers are stored encrypted. Reruns, the REST
  API and schedules (using default answers) support them.
- **Live output over WebSocket:** the job page receives new lines as soon as they are stored, through Django
  Channels on an ASGI server. If the WebSocket cannot be opened or drops, the page falls back to the previous
  polling. The connection checks the session, the second factor, project access and the `Origin` header.
- **External secrets:** credentials can read their secret from HashiCorp Vault or OpenBao (KV v2, token or
  AppRole) or from Azure Key Vault (service principal) at job start. Vaults are managed by administrators under
  **Administration › Secret stores** and released per project.
- **LDAP and Active Directory sign-in** with the Tachyon second factor, only over `ldaps://` or STARTTLS, optional
  required group (nested groups in AD), accounts linked by `objectGUID` or `entryUUID`.
- **OpenID Connect sign-in** for Microsoft Entra ID, Keycloak and GitLab (authorization code flow with PKCE and
  nonce). The provider enforces the second factor. Existing local accounts are never taken over.
- **Notifications** per project by e-mail (SMTP) and Microsoft Teams (Workflows webhook) for failed jobs, drift and
  optionally successful jobs, in the language of the channel, with a test button.
- **Schedules** with cron expressions and **drift detection**: scheduled check-mode runs show hosts whose state no
  longer matches the playbook, on a drift page and in the navigation.
- **REST API** with personal API tokens (hashed, expiring, optionally read-only) to start and follow jobs from
  GitLab CI, Azure DevOps or scripts. See `docs/api.md`.
- **Environments:** shared variables and environment variables per project, assigned to job templates.
- **Run a role:** a job template can run a single task file of a role through `include_role`.
- **Eight interface languages** (German, English, Spanish, French, Italian, Brazilian Portuguese, Simplified
  Chinese, Japanese) with a language switcher; the choice is saved per user.
- Hands-on lab (German) to run Tachyon on k3s in WSL and understand every part: `docs/operations/k3s-lab-wsl.md`.
- English operations guide for k3s on Debian 13 (`docs/operations/installation-k3s-debian13.md`).
- GitHub Actions for tests and for container images in the GitHub Container Registry with provenance and SBOM,
  and Dependabot.

### Changed

- The job template form is split into sections (general, what to run, where and sign-in, variables, execution,
  prompt on launch); checkboxes sit in their own row.
- Cards side by side have the same height; descriptions use the normal font, YAML and code stay monospace.
- README screenshots show the current interface.
- Forms are limited to a readable width; checkboxes line up with their labels; notification events in one row.
- Spanish plural forms completed (some counts were shown in German).
- Variables that switch off SSH host key checking (`ansible_host_key_checking`, `ansible_ssh_executable`,
  `StrictHostKeyChecking`/`UserKnownHostsFile` in `ansible_ssh_*_args` …) are rejected in templates, environments and
  inventories. `ProxyJump` stays allowed.
- Dependencies updated (filelock 4.7.0); test coverage with `pytest-cov` (91 % of lines).

- Audit log: period buttons (24 h, 7, 30, 90 days) instead of date fields.
- The page itself no longer scrolls; only the content area does. The footer is a little higher.
- `requirements.yml`: up to three attempts and a 120 second timeout per Galaxy request, because Galaxy sometimes
  answers slowly.
- Square look throughout: pills and navigation badges without round corners; counts of 0 in the job summary are
  grey instead of coloured.
- A `.gitignore` that keeps virtual environments, secrets (`.env`, keys, kubeconfig), caches and local folders out
  of Git.
- Jobs fail when an inventory source cannot be parsed (`ANSIBLE_INVENTORY_UNPARSED_FAILED`), also for static and
  repository inventories.
- Chinese and Japanese translations reviewed: consistent terms for the second factor and secrets.
- The web server runs as ASGI (Gunicorn with Uvicorn workers, `tachyon.asgi:application`) instead of WSGI.
- The Helm chart runs Celery Beat in its own pod (`tachyon-beat`, always one copy), so web and worker can run with
  several copies (`web.replicas`, `worker.replicas`, PodDisruptionBudgets, optional spreading across nodes).
  PostgreSQL can be an external, highly available cluster (`postgres.external`, for example CloudNativePG).
  Database backups stay with the CronJob.
- The container image builds its Python wheels in a separate stage, so the runtime image has no compiler.
- Updated dependencies: Celery 5.7, kombu 5.7, redis 8.2. Django stays on the 5.2 LTS series.
- GitHub Actions updated to their current major versions.
- Backup downloads are streamed in chunks, also under ASGI.

### Fixed

- Job templates from older versions whose playbook was a task file of a role (`roles/<name>/tasks/<file>.yml`) are
  switched to "Run role" by a migration. Ansible read such a file as a playbook and stopped with "… is not a valid
  attribute for a Play".
- Language selection in the footer was taller than the bar and opened below the screen edge.
- Ad hoc commands were canceled before they started, because jobs without a job template were treated as
  "template deleted".
- Deleting a credential that is still used by a job template or repository shows a message instead of an
  error 500.

### Security

- Webhook URLs, vault tokens and client secrets are stored encrypted (AES-256-GCM) and never written to the
  audit log.
- Teams webhooks only go to Microsoft Power Automate hosts by default (`TACHYON_NOTIFY_ALLOWED_HOSTS`), without
  redirects.
- LDAP filters are escaped, empty passwords are rejected before binding, and certificates are always verified.
