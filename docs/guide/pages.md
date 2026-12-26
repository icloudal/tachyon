# Every page at a glance

The menu on the left has a few areas. The pages of an area are the tabs above the content. Everything between **Projects** and
**Administration** belongs to the project you have open: click another one under **Projects** to switch.

Two things help everywhere: the ⓘ next to a field explains what belongs there, and `/` opens the search, which also finds pages.

## Overview of everything

| Page | What it is for | Read more |
|---|---|---|
| **Dashboards** | Numbers and charts of all your projects. Build your own, share them, show them on a wall display | [Dashboards](dashboards.md) |
| **Projects** | The projects you are a member of. Everything else belongs to exactly one project | [Your first job](first-job.md) |

## Run

| Page | What it is for | Read more |
|---|---|---|
| **Job templates** | Playbook, inventory and credentials in one place. Start jobs here | [Job templates](job-templates.md) |
| **Workflows** | Several job templates in a row, with an approval in between | [Workflows](workflows.md) |
| **Ad hoc** | One command without a playbook, for example a restart of a service | [Ad hoc commands](jobs.md#ad-hoc-commands) |

## Jobs

| Page | What it is for | Read more |
|---|---|---|
| **This project** | All jobs of the project with status, output and result per host | [Working with jobs](jobs.md) |
| **All projects** | The same for every project you may see | [Find a job](jobs.md#find-a-job) |

## Planning

| Page | What it is for | Read more |
|---|---|---|
| **Schedules** | Start job templates automatically. Below: times in which nothing may be changed | [Schedules](automation.md#schedules) |
| **Calendar** | The same schedules as a week or a month | [Schedules](automation.md#schedules) |
| **Drift** | Servers that no longer match the playbook | [Drift](jobs.md#drift) |

## Servers

| Page | What it is for | Read more |
|---|---|---|
| **Hosts** | Every server a job has run on, problems first, with its history | [Hosts](jobs.md#hosts) |
| **Updates** | When each server was last updated and whether a reboot is pending | [Updates](jobs.md#updates) |
| **Inventories** | The lists of your servers, in groups | [Inventories](sources.md#inventories) |

## Sources

| Page | What it is for | Read more |
|---|---|---|
| **Repositories** | The Git repositories with your playbooks | [Repositories](sources.md#repositories) |
| **Credentials** | Keys, passwords and tokens, stored encrypted | [Credentials](sources.md#credentials) |
| **Environments** | Variables that several job templates share | [Environments](sources.md#environments) |

## Project

| Page | What it is for | Read more |
|---|---|---|
| **Overview** | The start page of the project. You can rearrange it for yourself | [Overview of a project](dashboards.md#overview-of-a-project) |
| **Kanban** | A board for tasks and improvements | [Kanban board](kanban.md) |
| **Members** | Who may do what in this project | [Roles](first-job.md#1-create-a-project) |
| **Notifications** | Messages by e-mail, Teams, Slack, Mattermost or webhook, and alerts for limits | [Notifications](automation.md#notifications) |
| **Webhooks** | A push in GitLab or Azure DevOps starts a job | [Webhooks](automation.md#webhooks-from-gitlab-and-azure-devops) |

## Administration

Only administrators see this area.

| Page | What it is for | Read more |
|---|---|---|
| **Users** | Accounts: create, lock, reset the second factor | [Users](administration.md#users) |
| **Teams** | Give a whole group of people a role in projects | [Teams](administration.md#teams) |
| **Backups** | Schedule, copies outside the server, restore | [Backups](../operations/backups.md) |
| **Settings** | E-mail, single sign-on, LDAP, limits, monitoring | [Configuration](../operations/configuration.md) |
| **Audit log** | Who did what and when. Cannot be changed | [Audit log](administration.md#audit-log-and-components) |
| **Components** | Known vulnerabilities in the installed packages | [Components](administration.md#audit-log-and-components) |
| **Credential types** | Your own kinds of credentials, for example for a firewall API | [Credential types](administration.md#credential-types) |
| **Runner profiles** | On which Kubernetes nodes the jobs of a project run | [Runner profiles](../operations/configuration.md#runner-profiles) |
| **Secret stores** | Read passwords from Vault, OpenBao or Azure Key Vault | [Secret stores](../operations/configuration.md#secret-stores) |

## Your account and help

| Page | What it is for | Read more |
|---|---|---|
| **Your name › Security** | Password, second factor, recovery codes, recent sign-ins | [Your account](account.md) |
| **Your name › API tokens** | Access for scripts and pipelines | [REST API](../api.md) |
| **Help** | How the parts fit together, terms and roles | |
| **Info** | Version and licenses of the software used | |

You do not see a page? **Ad hoc** and **Webhooks** need the role Maintainer or Owner, **Administration** needs an administrator.
