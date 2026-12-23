# Windows servers

Ansible reaches Windows through WinRM, the remote management built into Windows.

## 1. Check WinRM on the server

In PowerShell as administrator:

```powershell
winrm enumerate winrm/config/listener
```

- `Transport = HTTPS`, port 5986: works without further settings.
- Only `Transport = HTTP`, port 5985: set `ansible_port: 5985` (see below). With `ntlm` the content is still encrypted.
  For production, set up HTTPS with a certificate of your own CA.
- No answer: `Enable-PSRemoting -Force`

## 2. Inventory in your repository

`inventories/windows/production.yml`:

```yaml
---
all:
  children:
    windows:
      hosts:
        win-01: { ansible_host: 192.0.2.21 }
      children:
        sql:
          hosts:
            sql-01: { ansible_host: 192.0.2.31 }
            sql-02: { ansible_host: 192.0.2.32 }
```

`inventories/windows/group_vars/windows.yml`. It also applies to `sql`, because that group is part of `windows`:

```yaml
---
ansible_connection: winrm
ansible_winrm_transport: ntlm
ansible_port: 5985    # only if there is no HTTPS listener
```

`collections/requirements.yml`:

```yaml
---
collections:
  - name: ansible.windows
```

For a failover cluster, enter the own address of each node, not the addresses of the cluster.

## 3. In Tachyon

1. **Resources › Credentials › New credential**, type **Windows (WinRM)**. User `DOMAIN\user` or a local account. The
   account needs administrator rights on the servers. Use a service account, not the domain administrator.
2. **Resources › Inventories › New inventory**, type **File in the repository**.
3. **Run › Job templates › New job template**: target system **Windows**, then select the credential under
   **Sign-in with user and password**.

A credential applies to all hosts of a job. Servers with different accounts need one job template each.

## 4. Test the connection

```yaml
---
- name: Test Windows connection
  hosts: windows
  gather_facts: false
  tasks:
    - name: Ping
      ansible.windows.win_ping:
```

Start with **Limit** set to one server. `ok` means that connection and sign-in work.

## Example: check services

Changes nothing. The output has one line per server; only servers with a problem show more.

```yaml
---
- name: Check Windows services
  hosts: windows
  gather_facts: false
  tasks:
    - name: Read all services
      ansible.windows.win_service_info:
      register: found

    - name: Check services
      ansible.builtin.assert:
        quiet: true
        that: missing | length == 0
        fail_msg: "Not running: {{ missing | join(', ') }}"
      vars:
        running: "{{ found.services | selectattr('state', 'equalto', 'started') | map(attribute='name') }}"
        missing: "{{ services_expected | difference(running) }}"
```

Which services belong to which group stands in the inventory, for example in `group_vars/sql.yml`:

```yaml
---
services_expected:
  - EventLog
  - MSSQLSERVER
```

`Get-Service` on the server shows the names; upper and lower case matter. Every group needs its own list, or a common one
in `group_vars/windows.yml`. Ansible calls a running service `started`.

With many servers, tick **Only changed and failed** above the output, or let a [schedule](automation.md) run the check
and send a message when it fails.

## Example: install updates

```yaml
---
- name: Windows updates
  hosts: windows
  serial: 1                 # one server after the other
  max_fail_percentage: 0    # stop at the first failure
  tasks:
    - name: Install updates
      ansible.windows.win_updates:
        category_names: [SecurityUpdates, CriticalUpdates]
        reboot: true
```

Check mode lists the updates and installs nothing. `serial: 1` does not know which node of a cluster is active: move the
database or the role away first.
