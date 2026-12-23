# Your first job

You need: an account in Tachyon, a Git repository with a playbook, and a Linux server you can reach by SSH key.
No playbook yet? Put this in your repository as `playbooks/ping.yml`. It only tests the connection:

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

**Start › Projects › New project**. Only administrators can do this. The short name follows the name; it is part of the
address and cannot be changed later. Add your colleagues under **Members**:

| Role | May |
|---|---|
| Viewer | see the project and its jobs |
| Operator | also start jobs |
| Maintainer | also edit job templates, inventories and credentials |
| Owner | also manage members and delete the project |

## 2. Store the credentials

**Resources › Credentials › New credential**. You usually need two:

- Type **Access token**: lets Tachyon read the Git repository. A token with read access is enough. For a public
  repository you do not need one.
- Type **SSH key**: signs in to your servers. Paste the private key and enter the user in **SSH user**.

## 3. Connect the repository

**Resources › Repositories › New repository**. Enter the Git address and the branch and select the access token.
**Test connection** in the list shows whether it works.

## 4. Create the inventory

**Resources › Inventories › New inventory**. Two common types:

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

## 5. Create the job template

**Run › Job templates › New job template**:

1. Name, repository and playbook. The playbook field shows the playbooks from the repository.
2. **Target system**: Linux. The form then only shows the fields you need.
3. Inventory and SSH key.
4. Optional, under **Execution**: **Limit** restricts the job to some servers. **Choose from inventory** shows the
   names, so there are no typing mistakes.

## 6. Start it

In the list of job templates, click the flask for **Check mode**. It shows what would change and changes nothing. If the
result looks right, click the play button for **Apply**.

At the end of the output is the summary:

| Word | Meaning |
|---|---|
| `ok` | reached and as it should be |
| `changed` | something was changed, or would be in check mode |
| `unreachable` | no connection or sign-in failed |
| `failed` | a step went wrong |

Something is red? See [When a job fails](troubleshooting.md).
