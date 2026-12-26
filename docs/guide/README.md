# User guide

For people who run Ansible with Tachyon. No previous knowledge of Tachyon needed.

**Start here**

1. [Examples to try](../../examples/README.md): a first job without a server, then with your own
2. [Your first job](first-job.md): from an empty project to the first result on your own servers
3. [Every page at a glance](pages.md): what each page is for
4. [When a job fails](troubleshooting.md): what the messages mean and what to do

**Set up a project**

5. [Repositories, credentials, inventories, environments](sources.md): every type with an example
6. [Job templates](job-templates.md): every field, questions at the start, check first
7. [Organize your repository](repository.md): playbooks and roles, Linux, Windows and SQL servers
8. [Windows servers](windows.md): connection, test, checking services, updates

**Every day**

9. [Working with jobs](jobs.md): start, read, find and compare jobs, hosts, updates, drift, ad hoc commands
10. [Schedules, notifications and webhooks](automation.md): run jobs automatically and hear about failures
11. [Workflows with approval](workflows.md): check, approve, apply
12. [Dashboards](dashboards.md): build, share, wall display
13. [Kanban board](kanban.md): collect improvements and work on them as a team

**Account and administration**

14. [Your account](account.md): password, second factor, recovery codes, API tokens, language
15. [For administrators](administration.md): users, teams, settings, backups, audit log
16. [Configuration](../operations/configuration.md): e-mail, single sign-on, Active Directory, monitoring, with example values

You want to look around first? The [live demo](https://icloudal.github.io/tachyon/) shows all pages with sample data.

Installing and updating Tachyon is described in the [operations guide](../operations/installation-k3s-debian13.md), access for
scripts under [REST API](../api.md).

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
| **Drift** | A server no longer matches the playbook |
