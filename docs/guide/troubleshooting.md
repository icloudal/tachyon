# When a job fails

The job page starts with **Causes of failure**: the failed step, the servers and the message. A click jumps to the place in
the output.

| Message | Cause | What to do |
|---|---|---|
| `Host key verification failed` | The SSH key of the server is unknown or has changed | Open the inventory, **Scan host keys**, compare, **Trust selected** |
| `Permission denied (publickey…)` | Wrong SSH key or user | Check the SSH key in the job template and the user in the credential |
| `Connection timed out` | Firewall or wrong port | Check the address, the port and the firewall |
| `No route to host` | Server is off, has another address, or a firewall rejects | Check the server and its IP address |
| `Failed to resolve` / `Could not resolve hostname` | Name or IP address in the inventory is wrong or incomplete | Correct `ansible_host` |
| `no hosts to target` | The limit matches no server | Compare the spelling, or use **Choose from inventory** |
| `port=5986` … `refused` | The Windows server has no HTTPS listener | [Windows servers](windows.md), step 1 |
| `credentials were rejected` | Wrong Windows user or password, or no administrator rights | Check the credential |
| `role … was not found` | The role is missing in the repository | Open **Content and structure** of the repository, it lists missing roles |
| `couldn't resolve module/action` | A collection is missing | Add it to `collections/requirements.yml` |
| `is not a valid attribute for a Play` | The file is a task file, not a playbook | Choose **Run a role**, or select another playbook |

**Rerun** starts the job again with the same settings. If you changed the job template, start the template instead.

Other questions: [open an issue](https://github.com/icloudal/tachyon/issues). Remove passwords, tokens and server names
from the output first.
