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

1. **Sources › Credentials › New credential**, type **Windows (WinRM)**. User `DOMAIN\user` or a local account. The
   account needs administrator rights on the servers. Use a service account, not the domain administrator.
2. **Servers › Inventories › New inventory**, type **File in the repository**.
3. **Run › Job templates › New job template**: target system **Windows**, then select the credential under
   **Sign-in with user and password**.

A credential applies to all hosts of a job. Servers with different accounts need one job template each.

## 4. Try it

The [examples](../../examples/README.md) contain three job templates for Windows, ready to import:

| Job template | What it does |
|---|---|
| **Windows: test connection** | Changes nothing. `ok` means that connection and sign-in work |
| **Windows: check services** | Changes nothing. Red if a service is missing or not running |
| **Windows: install updates** | Security and critical updates, one server after the other |

Start each of them with **Limit** set to one server first. If the connection fails: [When a job fails](troubleshooting.md).

### Your own list of services

Which services belong to which servers stands in the inventory, for example in `group_vars/sql.yml`:

```yaml
---
services_expected:
  - EventLog
  - MSSQLSERVER
```

`Get-Service` on the server shows the names; upper and lower case matter. A [schedule](automation.md#schedules) can run the check
every hour and send a message when it fails.

### Updates

- Check mode lists the updates and installs nothing.
- Windows says nothing for 10 to 60 minutes while it installs. The time limit of the example is four hours.
- `serial: 1` in the playbook takes one server after the other, `max_fail_percentage: 0` stops at the first problem. Ansible does not
  know which node of a cluster is active: move the database or the role away first.
