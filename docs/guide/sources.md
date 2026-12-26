# Repositories, credentials, inventories, environments

These four belong to a project. You set them up once, then every job template uses them. Maintainers and owners can edit them.

## Repositories

**Sources › Repositories › New repository** connects a Git server. Every job clones the repository fresh at one exact commit.

| Field | Example |
|---|---|
| **Git address** | `https://gitlab.example.org/ops/ansible.git` or `git@gitlab.example.org:ops/ansible.git` |
| **Branch** | `main` |
| **Credential** | Access token for `https://`, SSH key for `git@`. Empty for public repositories |
| **SSH host key** | Only for `git@`: the output of `ssh-keyscan gitlab.example.org`, compared with the fingerprint your Git server publishes |

A token that can only read is enough. Store it as a credential of the type **Access token**:

| Git server | Create there | Right |
|---|---|---|
| GitLab | Deploy token of the repository, with the user name `tachyon` | `read_repository` |
| GitHub | Fine-grained personal access token, only for this repository | Contents: read |
| Azure DevOps | Personal access token | Code: read |

In the list, **Test connection** shows whether it works, and the folder shows the
[content as a job will use it](repository.md#see-what-tachyon-finds).

## Credentials

**Sources › Credentials › New credential**. A secret is stored encrypted and never shown again, not even to you. To change it,
enter a new one.

| Type | Used for | What to enter |
|---|---|---|
| **SSH key** | Linux servers, or Git over SSH | Private key without passphrase, and the user on the servers |
| **Windows (WinRM)** | Windows servers | User and password, see [Windows servers](windows.md) |
| **Access token** | Git over HTTPS | The token |
| **Password** | `sudo` that asks for a password | The password |
| **Vault password** | Files encrypted with Ansible Vault | The password of the vault |
| **Proxmox API token** | Inventory from Proxmox VE | User `ansible@pve`, token ID and secret |
| **Azure service principal** | Inventory from Azure | Tenant, client and subscription ID, and the client secret |
| **Galaxy / Automation Hub token** | Collections from a private server | Address and token |

An administrator can add [types of your own](administration.md#credential-types). They then appear in the same list.

**A key only for Tachyon** can be removed again without locking anybody out:

```bash
ssh-keygen -t ed25519 -N "" -C tachyon -f tachyon_key
ssh-copy-id -i tachyon_key.pub ansible@web-01
```

Paste the content of `tachyon_key` into Tachyon, then delete this file. Keep `tachyon_key.pub` for the next servers.

## Inventories

**Servers › Inventories › New inventory**. Tachyon checks the list with `ansible-inventory` when you save it.

| Type | Take it if |
|---|---|
| **Static** | you want to type in a few servers |
| **File in the repository** | your inventory is already in Git. Changes there take effect with the next job |
| **Dynamic** | your virtual machines are in Proxmox VE or Azure. The list is read fresh for every job |
| **Combined** | one job needs servers from several inventories |

**Static**, format INI:

```ini
[web]
web-01 ansible_host=192.0.2.11
web-02 ansible_host=192.0.2.12 ansible_port=2222

[database]
db-01 ansible_host=192.0.2.21

[all:vars]
ansible_user=ansible
```

The same in YAML:

```yaml
all:
  vars:
    ansible_user: ansible
  children:
    web:
      hosts:
        web-01: { ansible_host: 192.0.2.11 }
        web-02: { ansible_host: 192.0.2.12, ansible_port: 2222 }
    database:
      hosts:
        db-01: { ansible_host: 192.0.2.21 }
```

**File in the repository:** click into **Path in the repository**, Tachyon suggests the files it finds. `group_vars/` and
`host_vars/` next to the file apply too.

**Dynamic:** choose the source and a credential that may only read. An example is filled in, you change the address or the
resource group:

```yaml
plugin: community.proxmox.proxmox
url: https://pve01.example.org:8006
validate_certs: true
want_facts: true
keyed_groups:
  - key: proxmox_tags_parsed      # a tag "web" becomes the group tag_web
    separator: ""
    prefix: tag_
filters:
  - proxmox_status == 'running'
```

- Proxmox VE: the role `PVEAuditor` on `/` is enough. A token with privilege separation needs this role itself, not only its
  user.
- Azure: the role **Reader** on the subscription or the resource groups is enough.
- Passwords do not belong in this text, Tachyon refuses them. If the source does not answer, the job fails.

**Combined:** tick the inventories and, if you like, enter a filter: `web:&production` are servers that are in both groups,
`all:!test` is everything except `test`.

### Trust the SSH keys of the servers

Ansible refuses a server it does not know. Open the inventory and click **Scan host keys**. Compare the fingerprints with the
output of this command on the server, then click **Trust selected**:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

After a new installation of a server the key is different. Scan again, and only accept it if you know the reason. For a dynamic
inventory, enter the keys under **Edit**.

## Environments

**Sources › Environments › New environment** holds variables for many job templates. A typical pair is `Test` and
`Production` with the same names and different values:

```yaml
# Variables (YAML)
ntp_servers: [ntp1.example.org, ntp2.example.org]
app_url: https://test.example.org
```

```bash
# Environment variables, one per line
HTTPS_PROXY=http://proxy.example.org:3128
```

Select it in the job template under **Variables**. If a name exists in both, the job template wins. Passwords do not belong
here, use a credential.
