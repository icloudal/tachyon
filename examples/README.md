# Examples to try

Ready-made playbooks and job templates. The first one needs no server at all.

## Your first job, without a server

You need a project in which you are **Maintainer** or **Owner**.

1. **Sources › Repositories › New repository**: name `Examples`, Git address `https://github.com/icloudal/tachyon.git`,
   branch `main`. The repository is public, so leave the credential empty.
2. **Servers › Inventories › New inventory**: name `This job`, type **File in the repository**, repository `Examples`, path
   `examples/inventories/localhost.yml`.
3. Download [job-templates.json](job-templates.json). In **Run › Job templates**, open **Export and import** (the arrow at the
   top) and choose **Import from file**. Tick **Hello** and save.
4. Click the play button of **Hello**: first **Check mode**, then **Apply**.

The message `Host github.com is not allowed` means that an administrator has limited the Git servers. Add `github.com` under
**Administration › Settings › Allowed targets**.

## Now with your own servers

> [!IMPORTANT]
> A job always runs the newest state of its branch. For real servers, copy the folder `examples` into a repository of your own
> and connect that one as `Examples`. Then nobody else can change what runs on your servers.

Use these names, so that the import finds everything:

| Create | Name | Content |
|---|---|---|
| Credential, type **SSH key** | `SSH key` | Private key and user of your Linux servers |
| Inventory, type **Static** | `Linux servers` | Your servers, see below. Then click **Scan host keys** |
| Credential, type **Windows (WinRM)** | `Windows account` | User and password, see [Windows servers](../docs/guide/windows.md) |
| Inventory, type **Static** | `Windows servers` | Your servers, see below |

```yaml
# Linux servers, format YAML
all:
  hosts:
    web-01: { ansible_host: 192.0.2.11 }
    web-02: { ansible_host: 192.0.2.12 }
```

```yaml
# Windows servers, format YAML
all:
  hosts:
    win-01: { ansible_host: 192.0.2.21 }
  vars:
    ansible_connection: winrm
    ansible_winrm_transport: ntlm
    ansible_port: 5985   # leave out if the server has an HTTPS listener
```

Then import `job-templates.json` again and tick the rest.

## What is in it

| Job template | Playbook | Changes something? |
|---|---|---|
| Hello | [hello.yml](playbooks/hello.yml) | No, only inside the job |
| Linux: test connection | [ping.yml](playbooks/ping.yml) | No |
| Linux: check servers | [linux-check.yml](playbooks/linux-check.yml) | No. Red if a disk is nearly full or a service has failed |
| Linux: manage a file | [linux-file.yml](playbooks/linux-file.yml) | One harmless file, `/etc/tachyon-example.txt` |
| Linux: install updates | [linux-updates.yml](playbooks/linux-updates.yml) | **Yes**, all updates. Asks whether to restart |
| Windows: test connection | [windows-ping.yml](playbooks/windows-ping.yml) | No |
| Windows: check services | [windows-services.yml](playbooks/windows-services.yml) | No. Red if a service is not running |
| Windows: install updates | [windows-updates.yml](playbooks/windows-updates.yml) | **Yes**, security and critical updates. Asks whether to restart |

The two update templates refuse **Apply** until check mode has succeeded within the last 24 hours. Limit the first run to one
server.

## Five things to try

1. **See a change before it happens.** Start **Linux: manage a file** in check mode. The output shows the new line in green,
   the server stays as it is.
2. **Apply it.** Start again with **Apply**: `changed`. Start once more: `ok`, because there is nothing left to do.
3. **Find drift.** Change the file on a server by hand, then run check mode again. **Planning › Drift** lists the server.
4. **Ask questions at the start.** **Hello** asks for a greeting. The question is the **Survey** of the job template.
5. **Do it every night.** Under **Planning › Schedules**, run **Linux: check servers** daily and add a
   [notification](../docs/guide/automation.md) for failed jobs.

Clean up: start **Linux: manage a file** with **Apply** and the variable `file_state: absent`.
