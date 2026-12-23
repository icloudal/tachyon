# Organize your repository

## Playbook or role?

- A **role** holds the steps, like a recipe: how to install Windows updates. It does not say where.
- A **playbook** says where and what: run this role on the group `windows`. Only a playbook can be started.

Start with a playbook that contains the steps itself. Make a role out of them once a second playbook needs the same steps.

## Linux and Windows apart

```
ansible.cfg
inventories/
  linux/production.yml
  windows/production.yml
playbooks/
  linux/updates.yml
  windows/updates.yml
  windows/sql-updates.yml
roles/
  updates/
  firewall/
  windows_updates/
  windows_services/
```

Roles lie directly in `roles/`, without folders in between: Ansible finds them by their short name and ansible-lint does not
complain. One line in `ansible.cfg` is enough:

```ini
[defaults]
roles_path = roles
```

Rules that keep it clean as it grows:

- A playbook is for one system only: `hosts: linux` or `hosts: windows`.
- Roles for Windows start with `windows_`. This way nobody confuses `updates` with `windows_updates`.
- A file in `group_vars/` has exactly the name of its group. Ansible silently ignores all others.
- Tachyon shows for each role whether it is for Linux or Windows, and warns if it does not match the target system of the job
  template.

After moving a playbook, change its path in the job templates that use it. Their schedules fail until then.

## SQL servers are Windows servers too

Use groups inside a group:

```yaml
windows:
  children:
    windows_servers:
      hosts:
        srv01:
    sql_servers:
      hosts:
        sql01:
        sql02:
```

`hosts: windows` is all of them, `hosts: sql_servers` only the SQL servers. They get the Windows roles and their own:

```yaml
- name: Patch SQL servers
  hosts: sql_servers
  serial: 1
  max_fail_percentage: 0
  roles:
    - windows_updates
    - windows_services
```

`serial: 1` takes one server after the other, `max_fail_percentage: 0` stops at the first problem.
The second role waits until the SQL services are running again.

## See what Tachyon finds

The folder icon in **Resources › Repositories** opens the content as a job will use it: files, playbooks, roles and a check
for roles that are missing, playbooks that repeat the work of a role, and `group_vars` without a group. Nothing is executed. **ansible-lint** on the same page checks the style of your playbooks.

- **Submodules** and **Git LFS** are switched on in the settings of the repository. Submodules must be on the same server.
- After a push, **Reload** shows the new state at once. Otherwise it takes up to five minutes.

## Different users or ports per host

Leave the user in the SSH credential empty and set it in the inventory, for example in `host_vars/web-04.yml`:

```yaml
ansible_user: alex
ansible_port: 2222
```

If servers need different keys, tick up to four more under **More SSH keys** in the job template.

## Several inventories in one job

An inventory of the type **Combined** joins several inventories of the project. The filter takes an Ansible pattern, for
example `webserver:&prod`.
