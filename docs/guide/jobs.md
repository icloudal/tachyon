# Working with jobs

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

- **Run › Jobs** shows the jobs of the open project, with status, period and search. Save a search under a name to use it
  again.
- **Start › All jobs** shows all projects you may see.
- Press `/` to jump to the search at the top. Type the name of a job template and press the arrow key and Enter: the
  start form opens. `#123` finds job number 123.

Tick several jobs to rerun or stop them together. Shift and click selects everything in between.

## Change values for one job

In the list of job templates, click the play button, then **More options**. What you enter there applies to this job
only.

To let operators change certain values, tick them in the job template under **Prompt on launch**. A **Survey** asks your
own questions:

```yaml
- var: stage
  label: Stage
  type: choice
  choices: [test, prod]
  required: true
```

The playbook then uses `{{ stage }}`.

## Tags and order of the hosts

**Tags and execution › Choose from repository** lists the tags of the chosen playbook, including those of its roles and
imported files. A tag marked **runs only when selected** (`never` in Ansible) switches everything else off when it is the
only one: choose `all` as well to run both. If the playbook sets `serial`, the form shows that order instead of forks.

## Force a check first

In the job template, **Tags and execution › Apply only after check mode** refuses Apply until a check with the same
values has succeeded within the given hours. Apply then runs exactly the commit that was checked.

## Environments

An environment holds variables for many job templates, for example a proxy or NTP servers for **Test** and
**Production**. Create it under **Resources › Environments** and select it in the job template under **Variables**. If a
name exists in both, the job template wins. Passwords do not belong here, use a credential.

## Hosts

**Resources › Hosts** lists every server a job has run on, problems first. The line at the top counts the servers in your
inventories; servers that are no longer in one are marked. A click shows its history and, if **Store
facts** is on in the job template, its operating system, memory and more.

## Updates

**Resources › Updates** shows for every host when it was last updated and whether a reboot is pending. After 30 days without an
update a host counts as outdated.

Tachyon does not ask the servers itself. It reads the results of your jobs: `apt` with `upgrade`, `dnf`, `yum` and `zypper` with
`name: "*"` and `state: latest`, and `win_updates`. A pending reboot comes from `win_updates` or from a task that looks for
`/var/run/reboot-required`. Hosts without such a job are **unknown**, and jobs from before this version do not count.

## Take job templates to another project

The download button on the list of job templates exports all of them, or those of the chosen label, as a JSON file. **Import
from file** in the other project first shows what will happen and saves only what you tick. Existing job templates are
overwritten only if you tick them.

The file contains no secrets. Repository, inventory, environment and credentials are looked up by name, so give them the same
names in both projects. If the repository or inventory is missing, the job template cannot be imported. A missing credential
stays empty.

## Drift

Drift means that a server no longer matches the playbook, for example after a change by hand. Run a job template
regularly in check mode, **Run › Drift** then shows the servers that differ. **Apply** brings them back. If the change was
intended, adapt the playbook.

## Ad hoc commands

**Run › Ad hoc** runs a single Ansible module without a playbook, for example `ping` or `service`. Only maintainers and
owners may do this, and every command is in the audit log.

Choose the target system first. For **Windows** you get the `win_` modules and the sign-in with user and password (WinRM),
for example `win_ping` to test the connection. Try it before you write a playbook. The connection itself, such as
`ansible_connection: winrm`, comes from the [inventory](windows.md#2-inventory-in-your-repository).
