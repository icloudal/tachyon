# Changelog

All notable changes to Tachyon are documented in this file.

The format is based on [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and this project follows
[Semantic Versioning](https://semver.org/). How a release is made:
[docs/operations/releasing.md](docs/operations/releasing.md).

## [Unreleased]

### Added

- **All jobs**: one list over all projects with status, period, project and search, in the navigation.
- Select several jobs to rerun or stop them, or several schedules to pause them. Every job is checked and logged one by
  one; the dialog lists what is affected.
- Forms ask before you leave them with unsaved changes.
- Job page: optional browser notification when the job is done, and the result in the tab title.
- Choose hosts by group: groups open to show their hosts, a selected group covers all of them.
- Search shows results while typing; a job template opens the start form directly.
- Inventories from a repository: the path field suggests the inventory files.
- Job templates have a **target system** (Linux, Windows, macOS, network devices, mixed): the form only shows the
  sign-in fields that fit. Roles are marked as Linux or Windows, with a warning if they do not match the target.
- Windows: credential type **Windows (WinRM)** and the package `pywinrm` in the runner. Custom credential types are now
  part of the list of kinds.
- Dashboards: up to three styles per chart type that alternate automatically, one color per metric, errors always red, and
  details (previous period, highest, lowest, average) in tall number widgets.
- Account › Security shows your recent sign-ins. The repository page starts with the README.
- Releases: `scripts/release.py` sets the version everywhere and closes the changelog; a tag creates the images and the
  GitHub release. Branches, pull requests and tags are described in `docs/operations/releasing.md`.
- Schedules: suggestions for the cron expression, the next three runs while typing, and the expression in words in the list.
- Error pages in the design of the app (not found, no access, expired form, server error), in all languages.
- Live demo on GitHub Pages: the real pages with sample data, without a server, rebuilt on every push.
- Job page: «What went wrong» right at the top, with the failed task, its hosts, the message and a hint; a click jumps to
  the line in the output.
- Tables can be sorted by clicking a column title, also across pages.
- Dashboards: slideshow in the normal window too, with a smooth transition; tabs that do not fit go into a «+N» menu with
  a filter; click the open tab to rename it; charts and legend highlight each other.
- Empty pages say what they are for and have a button for the first step.
- Download a dashboard as a JSON file and load it in another account or installation. The file holds only the layout and
  settings, no measured values; a loaded file opens in the editor before it is saved.
- Navigation: pin pages to the top (up to 8, stored per user); only one extra group stays open, so the menu fits the screen.
- Job list: search by job template, inventory, host, person and mode, and save filters under a name (per user and project).
- Dashboard editor: undo and redo (Ctrl+Z, Ctrl+Y), duplicate a widget, rare settings moved behind **Settings**.
- A click on a chart, number or legend opens the jobs behind it; this list and every chart can be downloaded as CSV.
- Share a dashboard with a project or a team, to view or to edit. Everybody only sees data of their own projects.
- Dashboards are tabs. A full-screen view for wall screens (button or `?tv=1`) fills the screen, and a slideshow (`?tv=slides`)
  shows one dashboard after another; the time is set per dashboard or for all in the bar at the top (`&sek=20`).
- Widget settings: larger window with a live preview; the size is changed by dragging an edge or the corner.
- Chart style: main colour per dashboard or chart (all seven orders checked for colour blindness), line shape, width and
  style, fill, points and position of the legend. Up to 50 groups in rankings, tables and the status history.
- Hovering a chart shows all series with their colours, also in the editor. The part under the mouse stands out, the rest
  fades, and legend and chart react together.
- New dashboards start from a template (overview, errors, hosts, duration, control, wall screen or empty). The widget catalogue
  is grouped by topic, every entry says which question it answers.
- **Fill gaps** enlarges widgets next to empty space; otherwise the chosen size is never changed.
- Alerts on numbers such as success rate, errors or duration, sent through the notification channels of the project when
  they start and when they recover.
- Compare a job with the last successful one or any other of the same template: settings, commit, hosts and tasks.
- Personal dashboards: every user can create several, name them, choose one as home page and arrange widgets by
  dragging and resizing (also with the keyboard). Optional fixed period and automatic refresh.
- Chart builder for dashboards: ten displays (line, area, bars, ranking, donut, number, gauge, heatmap, status history, table),
  eight metrics, seven groupings, filters, own period and thresholds, plus 39 ready-made charts.
- Job output grouped by task: collapse and expand, duration, changed and failed per task, and a button that jumps to the
  next error.
- Blocked periods and maintenance windows per project: define when Apply may start (weekly or once, per inventory). They
  apply to every way to start a job and are checked again when a waiting job really starts. Only owners can edit them.
- ansible-lint for repositories: runs isolated like a job but without hosts or their credentials; findings are listed per
  rule in the repository view.
- Retention: delete job output and jobs after a number of days (**Settings › Jobs**, default: never).
- Overview: hosts with the most errors; the success rate is drawn as a smooth curve that never leaves 0 to 100 %.
- More SSH keys per job template (up to four besides the main key); SSH tries them in turn.
- Git submodules and Git LFS per repository, only from the same Git server; the repository check reports them when they are
  used but switched off.
- `manage.py tachyon_restore`: restore a backup on the command line, also into the empty database of a new server.
- Lost jobs: running jobs send a heartbeat; after a worker crash the job ends as an error instead of staying «running»
  forever and blocking its template. Jobs missing from the queue are queued again.
- GitHub Actions workflow that installs Tachyon in a real k3s and runs a job, a restore and the network check.
- Breadcrumbs are links on all pages (e.g. Inventories › Linux goes back to the inventory list); categories without a page stay plain text.
- Host key scan: choose per host which keys to trust (new hosts preselected, changed hosts not); only the strongest key per host is kept (Ed25519 > ECDSA > RSA), weaker entries of the same host are removed when saving.

- `scripts/check_ui_clipping.py` checks about 40 pages at three window sizes for clipped tooltips and cut-off text.
- Job output can be enlarged to the whole window (button or Esc to close).

- Runner and job output messages in the language of the user who started the job (7 languages, German fallback);
  error lines are recognised in every language.
- Tags, skip tags and limit: «Choose from repository / inventory» opens a dialog with filter and checkboxes,
  groups and hosts listed separately; own patterns in the field are kept.
- Saving a job template checks playbook, role and task file against the repository just read.
- Form help texts are shown behind an info icon next to the label (all forms); checkboxes keep their short text.
- Playbook, role and task file fields open a visible list of the values read from the repository (filter while
  typing, arrow keys and Enter).
- `scripts/check_button_contrast.py` checks all button styles (normal and hover, page and dialog, light and dark)
  against WCAG AA.
- Job template form reads the selected repository automatically: playbooks and roles as suggestions, a warning
  for a playbook path that does not exist, tags from playbooks and task files, and groups and hosts of the
  selected inventory as clickable chips for limit, tags and skip tags.
- Tables adapt to the available width: empty columns are hidden, actions are right-aligned, and a table that
  does not fit (narrow window, browser zoom) shows each row as a compact card instead of overflowing.
- Repository view: structure as a grid of sections with counts; long lists collapse, long paths keep the file
  name readable; roles of a playbook are shown in the file preview.
- **Combined inventories:** join several static and dynamic inventories of a project, optionally filtered with an
  Ansible pattern (for example `webserver:&prod`); host keys of all sources are used.
- **Runner profiles** (System › Runner profiles): node selector, tolerations and resource limits for the job pods of
  selected projects, for example dedicated DMZ nodes. Job pods carry the labels `tachyon/project` and
  `tachyon/runner-profile` for own NetworkPolicies.
- **Global search** (field at the top, key `/`): projects, job templates, workflows, hosts, inventories,
  repositories, environments and job numbers across all visible projects.
- **Dark mode:** follows the system, switchable with the moon/sun button.
- **Large screens:** on wide monitors (from 2200 px, e.g. 4K without scaling) everything is scaled up evenly instead
  of leaving empty space.
- **Backup time in the browser:** Administration › Backups › Automatic backup sets on/off, time and number kept.
  Celery Beat and the Helm CronJob check every 15 minutes (`tachyon_backup --if-due`).
- **Navigation:** several groups can be open at the same time; the choice is remembered.
- **Header:** theme, account and sign-out form one bar.
- **New sign-in pages:** brand panel with an animated job preview, a plain form, and the connection (your IP and the
  server) at the bottom; the second-factor page offers the security key first, then the code.
- **Help for settings:** every field under Administration › Settings has an info icon with an explanation and an
  example.
- **Repository content and structure:** file tree with preview, detected playbooks, roles, collections,
  inventories and requirements, and a check whether every role a playbook uses will be found during the job.
  The connection test now shows a compact status with the time of the last check.
- **Roles and collections in the repository are found** when the playbook is in a subfolder: `roles/` and
  `collections/` at the top of the repository and `roles_path` / `collections_path` from the repository's
  `ansible.cfg` (only folders inside the repository) are searched.
- **Job output colours:** Tachyon notes in petrol, warnings in amber, errors (`[ERROR]`, `fatal:`) in red.
- **Requirements cache with symlinks:** collections that contain relative symlinks (e.g. community.general) are
  cached; absolute or escaping links are still refused. A cache problem no longer fails the job.
- **Runner errors are visible:** an unexpected error in the runner now ends the job with a readable message instead
  of an error without reason.
- **Tooltips at the screen edge** are aligned inwards instead of being cut off.
- **Security keys:** only external keys (e.g. YubiKey) can be registered; Windows Hello and other built-in
  authenticators are refused.
- **Rate limit for webhooks and the provisioning callback:** after 30 wrong keys from one address within 15 minutes,
  further requests get HTTP 429.
- **k3s practice test checklist** (`docs/betrieb/praxistest-k3s.md`).
- **Apply only after check mode:** a job template can require a successful check mode run (after its last change
  and within a number of hours) before apply; the template list shows a lock until then. Applies to every way of
  starting a job.
- **Custom credential types** (Administration › Credential types): fields and injectors in YAML, values reach the job
  as environment variables or unsafe variables, secret fields are encrypted and masked. Attach them to a job
  template under **Other credentials**.
- **Provisioning callback:** a new host calls a URL with a key and gets the job template applied to itself; the host
  is found by its IP address in the static inventory.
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

- Accessibility: small grey text has enough contrast in light and dark mode, links inside text are underlined, info buttons
  are larger. Checked on 47 pages with axe-core.
- ansible-lint: the job page lists the findings and says that nothing ran on the hosts; a click opens the file with the line
  marked. The repository page shows file and line without opening the rule first.
- Forms: groups of checkboxes are clickable fields over the full width, single checkboxes line up with the field beside them.
- Inventory page: groups with their number of hosts, long lists are shortened (tested with 237 hosts).
- Chart settings show colours, lines and other short choices directly instead of in lists; lists are no longer cut off by
  dialogs and open to the side with more room.
- Large numbers have thousands separators everywhere in dashboards, and the axis of charts fits the values more closely.
- Dashboards always fill the window: widgets grow into gaps, lists are tables with column titles (project included), and
  charts use the whole height. While editing, the chosen size still applies exactly.
- Job template form: only the necessary fields at first, everything else in folded groups with a short summary.
- Navigation: if the open page is pinned, its group below stays closed.
- Checkboxes and radio buttons have the design of the app in every browser.
- Phones: period and actions of a dashboard sit behind one button, dashboards are a selection list.
- Zeros in the result per host are grey; errors when reading a repository use the full width of the form.
- **New project** is only on the projects page.
- Save, cancel, close and similar buttons show only an icon; the name appears on hover and for screen readers.
- Navigation per project split into **Run** (job templates, jobs, workflows, ad hoc, schedules, drift),
  **Resources** (hosts, inventories, repositories, credentials, environments) and **Project** (members,
  notifications, webhooks).
- Rarely changed sections of the job template (execution, prompt on launch) are folded and show a summary of what
  differs from the defaults. In the launch form, maintainers see the values the template does not ask for folded
  as "as in the template".
- The job template form is split into sections (general, what to run, where and sign-in, variables, execution,
  prompt on launch); checkboxes sit in their own row.
- Cards side by side have the same height; descriptions use the normal font, YAML and code stay monospace.
- README screenshots and the roadmap image show the current state.
- **Load roles** lists every role with its task files; a click fills in role and task file.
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

- Tall number widgets stretched their curve, and the marker under the mouse did not match it.
- Tooltips: one design everywhere instead of the box of the browser, never cut off at an edge.
- Slideshow: the progress bar runs evenly and pauses without jumping.
- The start page asked the database five times per project for the first steps; now once for all projects.
- «Hosts affected» in the overview counted every host with a job instead of the hosts with errors.
- Workflow editor: labels of the new step were centred above their fields.
- «never» in the user list was not translated.
- Repository page: the structure showed the entries of the navigation.
- Rankings with more groups than shown displayed only the first row.
- The job page shows status, inventory, commit and the other facts on one common line, however long the texts are.
- Downloads, exports and static files are sent in pieces under ASGI instead of being read into memory first (Django warned
  «must consume synchronous iterators»).
- Invisible tooltips made many cards and phone pages scroll sideways.
- Lists in widgets show as many rows as fit instead of scrolling inside the widget.
- Dragging widgets on large, scaled screens did not follow the mouse, and the resize corner was invisible.
- Charts per host or job template load only the groups shown (tested with 5000 hosts and 400 job templates).
- Overview and dashboards with many stored jobs: with 100 000 jobs, 40 widgets over 90 days took 61 s, now 7 s.
- Job page on phones: the buttons in the header wrap instead of being cut off, and the result per host is compact.
- Drift: an Apply without errors after the check now clears the drift of those hosts; the page explains drift in three steps
  and has buttons for check mode and Apply.
- The note about vulnerable components disappears once read and only comes back for new vulnerabilities.
- Job page: the «Hosts» field showed the sum of tasks and repeated the table below; it now shows the duration. Notifications
  and the JSON webhook now report the number of hosts per state instead of the number of tasks.
- Jobs without output show a note instead of a large empty area; job list and filters are compact on phones.
- The selection «More credentials» (custom types) of a job template was never saved from the form.
- Copying a job template lost its custom credentials and failed if the provisioning callback was switched on.
- Restoring an older backup left newer tables behind, so the following migrations failed; the restore now replaces
  everything in one transaction and runs the migrations.
- Job output in Kubernetes: if the connection to the log breaks while the pod is running, Tachyon reconnects instead of
  ending the job as an error.
- The job page shows at most 500 hosts, problems first (large inventories).
- Restore page and several messages (users, backups, secret stores, YAML limits) were not translated.
- Long tooltips wrap instead of growing beyond the window.
- Host key scan: weaker entries of a known host can be removed (they stayed, because known hosts had no checkbox); the
  message shows the number of hosts trusted instead of the difference in lines.
- Job template form: a playbook pushed a moment ago is no longer rejected because of the five-minute cache, and very
  large repositories (more than 5000 files) no longer lead to wrong rejections.
- No more coloured side stripes on boxes (host key steps, changed hosts, notes, sign-in errors); square corners.
- Tooltips are no longer cut off: below the element when there is no room above (e.g. enlarged job output),
  aligned to the free side near edges, table cards no longer clip them, card view aligns action tooltips.
- Task file suggestions now only list files of the selected role (a task file of another role could be chosen).
- Job templates with launch questions show the same buttons as all others; the mode chosen with the button is not asked again in the launch form.
- Job detail shows the status with icon and text; the error icon was replaced.
- Confirm dialog: the red confirm button became unreadable on hover; buttons in dark mode had too little contrast.
- Confirm messages (delete, apply, reset) were not translated.
- Text areas could be dragged wider than the card; they now grow with the content up to a limit and then scroll.
- Forms and the content area use the full width on large screens.
- Job templates from older versions whose playbook was a task file of a role (`roles/<name>/tasks/<file>.yml`) are
  switched to "Run role" by a migration. Ansible read such a file as a playbook and stopped with "… is not a valid
  attribute for a Play".
- Language selection in the footer was taller than the bar and opened below the screen edge.
- Ad hoc commands were canceled before they started, because jobs without a job template were treated as
  "template deleted".
- Deleting a credential that is still used by a job template or repository shows a message instead of an
  error 500.

### Security

- Passwords containing `"`, `\` or non-ASCII characters are now also masked inside Ansible's JSON output; before, they were
  readable there.
- The Git token is only sent to the Git server of the repository, not to a server it redirects to.
- Credentials used as additional keys or custom credentials of a job template can no longer be deleted silently.
- Host key scan: another key type for an already known host is now shown as **Changed** and not preselected. Before, it
  counted as new, was preselected and replaced the stored key.
- Launch variables (form and API) are passed as `!unsafe` like survey answers; operators cannot set `ansible_*`
  variables at launch. Before, Jinja in launch variables could run code in the job and read its credentials.
- Apply after check mode is bound to the checked values (inventory, environment, limit, tags, variables, options) and
  runs only on the checked commit; a check started before the last template change no longer counts.
- Requirements cache: checksums are accepted only before the playbook starts, and each job pod mounts only the cache
  folder of its own project.
- Password answers of surveys are masked in the output; facts are masked before JSON escaping.
- Environments can no longer set `ANSIBLE_SSH_HOST_KEY_CHECKING`, `ANSIBLE_PARAMIKO_HOST_KEY_CHECKING` or other SSH
  and connection settings; SSH argument variables with Jinja are rejected.
- YAML input is limited in size, depth and nodes after alias expansion (no "billion laughs").
- Login and second factor: attempts are counted before they are checked (no parallel bypass); the second factor has
  its own counter that a new password login does not reset.
- Workflows started by a webhook record the pushing user when the name or e-mail matches an account, so that person
  cannot approve their own push. Parallel provisioning callbacks for the same host start only one job.
- OpenID Connect: the user name counts as proof of an allowed domain only for Entra ID.
- Long job output: the job page shows the last 5000 lines; the download contains everything.
- Webhook URLs, vault tokens and client secrets are stored encrypted (AES-256-GCM) and never written to the
  audit log.
- Teams webhooks only go to Microsoft Power Automate hosts by default (`TACHYON_NOTIFY_ALLOWED_HOSTS`), without
  redirects.
- LDAP filters are escaped, empty passwords are rejected before binding, and certificates are always verified.
