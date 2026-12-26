# Schedules, notifications and webhooks

## Schedules

**Planning › Schedules › New schedule**. Choose the job template and the mode, then how often it runs: **Daily**, on certain
**Weekdays**, **Monthly** or **Several times a day**. The next three runs appear right below.

| Good for a start | Mode | Repeat |
|---|---|---|
| Find servers that differ from the playbook | Check mode | Daily, at night |
| Check services and disks | Check mode or Apply, if the playbook only reads | Several times a day |
| Install updates | Apply | Monthly, together with a maintenance window |

- To pause several schedules at once, tick them in the list and click **Pause**.
- **Calendar** shows the same schedules as a week or a month. A lock marks an Apply that will not start because of a blocked
  period, a warning sign marks jobs that start at the same time on the same inventory.

## Blocked periods and maintenance windows

Below the schedules, an owner decides when Apply may start. Check mode is always allowed.

| Type | Effect | Example |
|---|---|---|
| **Blocked period** | No Apply during this time | Monday to Friday, 07:00 to 18:00 |
| **Maintenance window** | Apply only during this time | Sunday, 01:00 to 05:00 |

This applies to everyone: by hand, by schedule, workflow, webhook and through the API. Without a selection it applies to all
inventories of the project. An end before the start, for example 22:00 to 04:00, means the next morning.

## Notifications

**Project › Notifications › New channel** sends messages about this project.

| Type | What to enter | Where to get it |
|---|---|---|
| **E-mail** | Recipients | An administrator sets up the [mail server](../operations/configuration.md#e-mail-smtp) first |
| **Microsoft Teams** | Webhook URL | In the channel, **Workflows**, template *Post to a channel when a webhook request is received* ([Microsoft](https://support.microsoft.com/en-gb/office/create-incoming-webhooks-with-workflows-for-microsoft-teams-8ae491c7-0394-4861-ba59-055e33f75498)) |
| **Slack** | Webhook URL | *Incoming Webhooks* of a Slack app, address `https://hooks.slack.com/…` |
| **Mattermost** | Webhook URL | *Integrations › Incoming Webhooks* |
| **Own webhook (JSON)** | Any `https://` address | Your ticket system or monitoring, see [the data](#data-of-your-own-webhook) |

Teams and Slack work at once. For Mattermost and your own webhook, an administrator adds the domain under **Administration ›
Settings › Allowed targets**. The paper plane in the list sends a test message.

| Event | Sent when | On at first |
|---|---|---|
| **Failed jobs** | a job ends with an error | yes |
| **Drift detected** | check mode finds servers that differ | yes |
| **Alert triggered** | an alert starts or is over, see below | yes |
| **Successful jobs** | a job ends well | |
| **Job started** | a job starts | |
| **Approval needed** | a workflow waits for a person | |
| **Backup failed** | a backup of Tachyon fails. Only administrators see it | |

### Alerts

An alert watches a number, not a single job. **Project › Notifications › New alert**, for example:

| Metric | Limit | Period | Tells you |
|---|---|---|---|
| **Success rate** | below 90 | last 24 h | that many jobs fail |
| **Avg. duration** | above 30 | last 7 days | that jobs have become slow |
| **Jobs** | below 1 | last 24 h | that the nightly job did not run |

Rates are in percent, durations in minutes. **Only from this many jobs** avoids a message because of a single job. Tachyon checks
every 5 minutes and reports only a change: when the limit is crossed, and when all is well again.

### Data of your own webhook

```json
{"source": "tachyon", "event": "failed", "title": "…", "text": "…", "url": "https://…", "facts": {"Project": "…"},
 "run": {"id": 148, "project": "infrastructure", "template": "Updates", "status": "failed", "mode": "run",
         "hosts": {"ok": 11, "changed": 0, "failed": 1, "unreachable": 0}}}
```

`event` is `failed`, `success`, `drift`, `start`, `approval`, `alert`, `backup` or `test`. An approval has `workflow_run` instead of
`run`, an alert has `alert`.

## Webhooks from GitLab and Azure DevOps

The other direction: a push or a merge starts a job template or a workflow. Create it under **Project › Webhooks › New webhook**.
Tachyon then shows the address and a secret. The secret is shown only once.

| Source | Where to enter both | Secret |
|---|---|---|
| **GitLab** | *Project › Settings › Webhooks*, *Push events* or *Merge request events* | *Secret token* |
| **Azure DevOps** | *Project settings › Service hooks › Web Hooks*, *Code pushed* or *Pull request merge attempted* | Basic authentication: any user name, the secret as password |

- **Branch** limits it to one branch, for example `main`. Empty means any branch.
- A push that starts check mode is a safe beginning: you see at once what the change would do.
- The list shows the last call and its result. If nothing arrives, the Git server cannot reach Tachyon: Azure DevOps in the
  cloud needs an address that is reachable from the internet.
