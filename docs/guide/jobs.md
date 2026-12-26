# Working with jobs

## Start a job

In the list of job templates, click the play button and choose the mode:

- **Check mode** shows what would change and changes nothing. Always start with it.
- **Apply** makes the changes.

**More options** changes the inventory, the limit, variables and more for this one job. What operators may change there is decided
in the [job template](job-templates.md#let-others-change-values).

## Read a job

The page of a job shows, from top to bottom: status and settings, **Causes of failure** if it failed, the result per host
and the output.

- **Next error** jumps to the next problem. **Only changed and failed** hides everything that went fine.
- While a task runs for more than ten seconds, the bar at the bottom shows for how long and which hosts are still missing.
  Windows updates stay silent for 10 to 60 minutes: set the time limit of the job template high enough.
- **Collapse tasks** leaves one line per task.
- The bell tells you in the browser when a running job is done. Keep the page open; it may be in the background.
- **Rerun** starts a new job with the same settings. After a failure, a second button runs only the failed hosts.
- The arrows next to **Rerun** compare the job with the last successful one: settings, hosts and tasks.

## Find a job

- **Jobs** shows the jobs of the open project, with status, period and search. Save a search under a name to use it
  again.
- **Jobs › All projects** shows all projects you may see.
- Press `/` to jump to the search at the top. Type the name of a job template and press the arrow key and Enter: the
  start form opens. `#123` finds job number 123.

Tick several jobs to rerun or stop them together. Shift and click selects everything in between.

## Hosts

**Servers › Hosts** lists every server a job has run on, problems first. The line at the top counts the servers in your
inventories; servers that are no longer in one are marked. A click shows the history of a server and, if **Store facts** is on in
the job template, its operating system, memory and more.

## Updates

**Servers › Updates** shows for every host when it was last updated and whether a reboot is pending. After 30 days without an
update a host counts as outdated.

Tachyon does not ask the servers itself. It reads the results of your jobs: `apt` with `upgrade`, `dnf`, `yum` and `zypper` with
`name: "*"` and `state: latest`, and `win_updates`. A pending reboot comes from `win_updates` or from a task that looks for
`/var/run/reboot-required`. Hosts without such a job are **unknown**.

## Drift

Drift means that a server no longer matches the playbook, for example after a change by hand.

1. Run a job template in check mode, best every night with a [schedule](automation.md#schedules).
2. **Planning › Drift** shows the servers that differ in the latest check of each job template.
3. Open the job to see which lines differ. **Apply** brings the servers back. If the change was intended, adapt the playbook.

Check mode usually skips tasks with `command` or `shell`, so drift stays invisible there.

## Ad hoc commands

**Run › Ad hoc** runs a single Ansible module without a playbook, for example `ping` or `service`. Only maintainers and
owners may do this, and every command is in the audit log.

Choose the target system first. For **Windows** you get the `win_` modules and the sign-in with user and password (WinRM),
for example `win_ping` to test the connection. Try it before you write a playbook. The connection itself, such as
`ansible_connection: winrm`, comes from the [inventory](windows.md#2-inventory-in-your-repository).
