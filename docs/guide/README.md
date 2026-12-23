# User guide

For people who run Ansible with Tachyon. No previous knowledge of Tachyon needed.

**Start here**

1. [Your first job](first-job.md): from an empty project to the first result
2. [Windows servers](windows.md): connection, test, checking services, updates
3. [When a job fails](troubleshooting.md): what the messages mean and what to do
4. [Organize your repository](repository.md): playbooks and roles, Linux, Windows and SQL servers

**Every day**

5. [Working with jobs](jobs.md): read, find and compare jobs, surveys, environments, hosts, drift, ad hoc commands
6. [Schedules and notifications](automation.md): run jobs automatically and hear about failures
7. [Workflows with approval](workflows.md): check, approve, apply
8. [Dashboards](dashboards.md): build, share, wall display, alerts
9. [Kanban board](kanban.md): collect improvements and work on them as a team

**Account and administration**

10. [Your account](account.md): password, second factor, recovery codes, API tokens, language
11. [For administrators](administration.md): people, teams, settings, backups, security

You want to look around first? The [live demo](https://icloudal.github.io/tachyon/) shows all pages with sample data.

Installing and operating Tachyon is described in the
[operations guide](../operations/installation-k3s-debian13.md), the REST API in [api.md](../api.md).

## The words you will meet

| Word | Meaning |
|---|---|
| **Project** | A team's own area. Only members see it |
| **Repository** | The Git repository with your playbooks |
| **Credential** | A key or password, stored encrypted and never shown again |
| **Inventory** | The list of your servers, in groups |
| **Job template** | Playbook, inventory and credential together: everything needed to start |
| **Job** | One run of a job template, with its output |
| **Check mode** | Shows what would change. Changes nothing |
| **Apply** | Makes the changes |
