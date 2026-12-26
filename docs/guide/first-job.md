# Your first job

No server at hand? The [examples](../../examples/README.md) start with a job that needs none.

For this guide you need an account in Tachyon, a Git repository with a playbook, and a Linux server you can reach by SSH key.
For Windows, read [Windows servers](windows.md) as well. No playbook yet? Put this in your repository as `playbooks/ping.yml`. It
only tests the connection:

```yaml
---
- name: Test connection
  hosts: all
  gather_facts: false
  tasks:
    - name: Ping
      ansible.builtin.ping:
```

## 1. Create a project

**Projects › New project**. No such button? Then an administrator has to create the project or give you the right **Can create
projects**. The short name is part of the address.

Add your colleagues under **Project › Members**:

| Role | May |
|---|---|
| **Viewer** | see the project, its jobs and their output |
| **Operator** | also start and stop jobs, and work on Kanban cards |
| **Maintainer** | also edit job templates, inventories, credentials and schedules, approve workflows, use ad hoc commands |
| **Owner** | also manage members, set blocked periods and delete the project |

## 2. Store the credentials

**Sources › Credentials › New credential**. You usually need two:

- Type **Access token**: lets Tachyon read the Git repository. For a public repository you do not need one.
  [Where to create the token](sources.md#repositories)
- Type **SSH key**: signs in to your servers. Paste the private key and enter the user in **SSH user**.
  [How to make a key only for Tachyon](sources.md#credentials)

## 3. Connect the repository

**Sources › Repositories › New repository**. Enter the Git address and the branch and select the access token.
**Test connection** in the list shows whether it works.

## 4. Create the inventory

**Servers › Inventories › New inventory**. Two common types:

- **File in the repository**: click into **Path in the repository**, Tachyon suggests the inventory files it finds.
  Changes in Git take effect with the next job.
- **Static (maintained here)**: you type in the list yourself:

```ini
[web]
web-01 ansible_host=192.0.2.11
web-02 ansible_host=192.0.2.12
```

Then open the inventory and click **Scan host keys**. Tachyon shows the SSH keys of the servers. Compare them, then
click **Trust selected**. Without this step Ansible refuses the connection, because it could be the wrong server.
More types and examples: [Inventories](sources.md#inventories)

## 5. Create the job template

**Run › Job templates › New job template**:

1. **Target system**: Linux. The form then only shows the playbooks and fields that fit.
2. Name, repository and playbook. The playbook field shows the playbooks from the repository.
3. Inventory and SSH key. Optional: **Limit** restricts the job to some servers. **Choose from inventory** shows the
   names, so there are no typing mistakes.

All fields are explained under [Job templates](job-templates.md).

## 6. Start it

In the list of job templates, click the play button. **Check mode** is preselected: it shows what would change and
changes nothing. If the result looks right, start again with **Apply**.

At the end of the output is the summary:

| Word | Meaning |
|---|---|
| `ok` | reached and as it should be |
| `changed` | something was changed, or would be in check mode |
| `unreachable` | no connection or sign-in failed |
| `failed` | a step went wrong |

Something is red? See [When a job fails](troubleshooting.md).

## 7. What next

- Run it every night in check mode: [Schedules](automation.md#schedules)
- Get a message when it fails: [Notifications](automation.md#notifications)
- Let a second person approve changes: [Workflows](workflows.md)
- See what else there is: [Every page at a glance](pages.md)
