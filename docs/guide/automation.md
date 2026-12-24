# Schedules and notifications

## Run a job automatically

**Planning › Schedules › New schedule**. Choose the job template and the mode, then how often it runs: **Daily**, on certain
**Weekdays**, **Monthly** or **Several times a day**. The next three runs appear right below.

A good start is check mode every night. It changes nothing, and **Drift** shows in the morning which servers differ from
the playbook.

To pause several schedules at once, tick them in the list and click **Pause**.

**Week** and **Month** at the top show the same schedules as a calendar. Month suits jobs that run rarely, such as monthly
updates. You see at a glance what starts when. A lock marks an Apply
that will not start because of a blocked period, a warning sign marks jobs that start at the same time on the same
inventory. Schedules with many starts a day are shown once per day with their number.

## Hear about failures

**Project › Notifications › New channel**: e-mail, Microsoft Teams or your own webhook. Choose the events, for example
**Failed jobs** and **Drift detected**. E-mail needs an SMTP server, which an administrator enters under
**Administration › Settings**.

## Protect working hours

Under **Schedules › Blocked periods and maintenance windows** an owner decides when Apply may start. This applies to
everyone: by hand, by schedule and through the API. Check mode is always allowed.
