# Job templates

A job template holds everything a job needs: playbook, inventory and credentials. You fill it in once, after that a click is
enough. Create it under **Run › Job templates › New job template**.

## The form, card by card

**General**

| Field | What to enter |
|---|---|
| **Target system** | Linux, Windows, macOS, network devices or mixed. The form then only shows what fits |
| **Repository** | Where the playbook is, see [Repositories](sources.md#repositories) |
| **Type** | **Run a playbook**, or **Run a role** to start a single role without a playbook of its own |
| **Playbook** | Choose from the list, Tachyon reads it from the repository |

**Target and authentication**

| Field | What to enter |
|---|---|
| **Inventory** | On which servers it runs |
| **Limit** | Only some of them: `web-01`, `web-0*` or `web:!web-03`. Empty: all |
| **SSH key for the hosts** | For Linux. More keys for single servers are possible |
| **Sign-in with user and password** | For Windows, see [Windows servers](windows.md) |
| **Vault password** | Only if files in the repository are encrypted with Ansible Vault |
| **Become password** | Only if `sudo` asks for a password on the servers |

**Tags and execution**

| Field | What to enter |
|---|---|
| **Tags**, **Skip tags** | Run or leave out parts of the playbook. **Choose from repository** lists them |
| **Forks** | How many servers at the same time. Default 5 |
| **Time limit in seconds** | The job is stopped after this time. Default 3600, for Windows updates better 14400 |
| **Verbosity** | More details in the output, for troubleshooting |
| **Apply only after check mode** | See [below](#force-a-check-first) |

**Variables and options**

| Field | What to enter |
|---|---|
| **Environment** | Shared variables, see [Environments](sources.md#environments) |
| **Extra variables** | Variables only for this job template, as YAML: `packages: [htop, curl]` |
| **Become (sudo)** | Run as root. Not needed if the playbook says `become: true` |
| **Diff** | Show the changed lines of files |
| **Install dependencies** | Install collections and roles from `requirements.yml` first, see [Repository](repository.md#collections-and-roles-from-others) |
| **Store facts** | Show operating system, memory and more under **Servers › Hosts** |
| **Allow concurrent jobs** | Off: a second job waits until the first one is done |

**Labels**, for example `linux, updates`, give the list a filter. The other cards, **Prompt on launch** and **Survey**, are
explained next.

## Let others change values

Whoever starts a job normally cannot change anything. Tick under **Prompt on launch** what they may enter, for example
**Limit**. Maintainers and owners can change every value for a single job: play button, then **More options**.

## Survey: ask your own questions

A survey shows a form before the job starts. The answers become variables of the playbook.

```yaml
- var: version
  label: Version to install
  help: For example 2.4.1
  required: true
- var: stage
  label: Stage
  type: choice
  choices: [test, production]
  default: test
- var: restart
  label: Restart the service afterwards
  type: boolean
  default: false
- var: servers_at_once
  type: integer
  min: 1
  max: 10
  default: 2
- var: db_password
  label: Database password
  type: password
```

In the playbook, use `{{ version }}`, `{{ stage }}` and so on.

| Type | Shows |
|---|---|
| `text`, `textarea` | One line, or several. `text` is the default |
| `integer`, `float` | A number, with `min` and `max` if you like |
| `choice`, `multichoice` | One or several of the `choices` |
| `boolean` | Yes or no |
| `password` | Hidden input. Stored encrypted, masked in the output, no `default` |

A survey has at most 30 questions. Names starting with `ansible_` are not allowed, and an answer cannot contain `{{ … }}`.

## Force a check first

**Apply only after check mode** refuses Apply until a check with the same values has succeeded within this number of hours.
Apply then runs exactly the commit that was checked. A good value for updates is `24`.

## Tags and order of the hosts

A tag marked **runs only when selected** (`never` in Ansible) switches everything else off when it is the only one: choose `all`
as well to run both. If the playbook sets `serial`, the form shows that order instead of the forks.

## Take job templates to another project

The download button above the list exports all job templates, or those of the chosen label, as a JSON file. **Import from
file** in the other project shows first what will happen and saves only what you tick.

The file contains no secrets. Repository, inventory, environment and credentials are found by their name, so give them the same
names in both projects. Without the repository or the inventory, a job template cannot be imported. A missing credential stays
empty.

Ready-made templates to import: [examples](../../examples/README.md).

## Provisioning callback

A new server can fetch its configuration itself. On the page of a saved job template, **Provisioning callback › Switch on
callback** shows an address and a key, once. The server calls:

```bash
curl -fsS -X POST -H "X-Tachyon-Key: <key>" https://tachyon.example.org/callback/<uuid>
```

Tachyon finds the server by its IP address in the static inventory of the job template and starts the job only for it. Behind a
reverse proxy, the real address has to [arrive at Tachyon](../operations/installation-k3s-debian13.md#behind-your-own-reverse-proxy).
