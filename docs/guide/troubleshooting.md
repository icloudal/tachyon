# When a job fails

The job page starts with **Causes of failure**: the failed step, the servers and the message. A click jumps to the place in
the output. Find the message here:

## The job does not start

| Message | Cause | What to do |
|---|---|---|
| `Apply is locked: first run in check mode …` | The job template wants a check first | Start check mode with the same values, then Apply |
| `Apply is blocked by the blocked period …` | An owner has forbidden changes at this time | Wait for the time shown, or ask an owner |
| Stays on **queued** | Another job is running, by default one at a time | Wait, or an administrator raises `runs.maxParallel` |

## Git repository

| Message | Cause | What to do |
|---|---|---|
| `Host … is not allowed` | Only certain Git servers are allowed | An administrator adds it under **Administration › Settings › Allowed targets** |
| `Authentication failed` | Token wrong, expired or without read access | Create a [new token](sources.md#repositories) and enter it in the credential |
| `could not read Username` | The repository is private and has no credential | Choose a credential with a token in the repository |
| `Remote branch … not found` | The branch has another name | Correct the branch in the repository |
| `File not found in the repository` | The playbook was moved or renamed | Choose it again in the job template |
| `role … was not found` | The role is missing in the repository | Open **Content and structure** of the repository, it lists missing roles |
| `couldn't resolve module/action` | A collection is missing | Add it to [`collections/requirements.yml`](repository.md#collections-and-roles-from-others) |
| `is not a valid attribute for a Play` | The file is a task file, not a playbook | Choose **Run a role**, or select another playbook |

## Connection to the servers

| Message | Cause | What to do |
|---|---|---|
| `Host key verification failed` | The SSH key of the server is unknown or has changed | Open the inventory, **Scan host keys**, compare, **Trust selected** |
| `Permission denied (publickey…)` | Wrong SSH key or user | Check the SSH key in the job template and the user in the credential |
| `Connection timed out` | Firewall or wrong port | Check the address, the port and the firewall |
| `No route to host` | Server is off, has another address, or a firewall rejects | Check the server and its IP address |
| `Failed to resolve` / `Could not resolve hostname` | Name or IP address in the inventory is wrong or incomplete | Correct `ansible_host` |
| `no hosts to target` | The limit matches no server | Compare the spelling, or use **Choose from inventory** |
| `Missing sudo password`, `Incorrect sudo password` | `sudo` asks for a password | Choose a **Become password** in the job template, or correct the credential |
| `port=5986` … `refused` | The Windows server has no HTTPS listener | [Windows servers](windows.md), step 1 |
| `credentials were rejected` | Wrong Windows user or password, or no administrator rights | Check the credential |

Only one server is affected? Test it alone: **Run › Ad hoc**, module `ping` (Windows: `win_ping`).

**A port that Tachyon may not use:** jobs only reach the ports 22, 443, 5985, 5986 and 8006. For SSH on another port, an
administrator adds it to [`runs.egressPorts`](../operations/configuration.md#ports-that-jobs-may-reach).

## The job stops

| Message | Cause | What to do |
|---|---|---|
| `Timeout after … seconds` | The time limit of the job template | Raise **Time limit in seconds** |
| `The runner ended without a result (exit code 137)` | The job needed more memory than allowed | Lower **Forks**, or an administrator raises **Memory per job pod** |

## No message or no webhook

- **Notifications:** click the paper plane next to the channel, it sends a test message. E-mail needs a
  [mail server](../operations/configuration.md#e-mail-smtp) first.
- **Webhook from Git:** the list under **Project › Webhooks** shows the last call and its result. No call at all means that the Git
  server cannot reach Tachyon.

**Rerun** starts the job again with the same settings. If you changed the job template, start the template instead.

Other questions: [open an issue](https://github.com/icloudal/tachyon/issues). Remove passwords, tokens and server names
from the output first.
