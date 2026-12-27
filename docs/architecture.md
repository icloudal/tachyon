# Architecture

How Tachyon is built, where a job runs and how the data fits together.

## Where does a job run?

One setting decides it: `TACHYON_EXECUTOR`.

| Setup | `TACHYON_EXECUTOR` | The job runs … |
|---|---|---|
| Development on your PC (WSL, `scripts/wsl-start.sh`) | `local` | in the Celery worker process on your PC, in a temporary folder `/tmp/tachyon-run-…` |
| Production (Helm chart on k3s) | `kubernetes` | in its own short-lived pod in the namespace `tachyon-runs` |

In production `local` is refused at start (`TACHYON_ENV=prod` only accepts `kubernetes`), so a job can never
run inside the web or worker pod. The target hosts are reached over SSH (or WinRM) from where the job runs: in
development from your PC, in production from the job pod.

## Components

```mermaid
flowchart LR
    B[Browser] -- HTTPS / WebSocket --> W[Web<br>Django, ASGI]
    CI[GitLab CI / scripts] -- REST API --> W
    W --> DB[(PostgreSQL)]
    W -- queue job --> R[(Redis)]
    R --> WK[Worker<br>Celery]
    R --> TK[Tasks<br>Celery]
    BT[Beat<br>clock] --> R
    TK --> DB
    WK --> DB
    WK -- local --> L[ansible-playbook<br>in /tmp on the same machine]
    WK -- kubernetes --> P[Job pod<br>runner image]
    L -- SSH --> H[Target hosts]
    P -- SSH --> H
    P -. Git / Galaxy / Proxmox / Azure .-> X[External services]
```

| Component | Task | Copies in production |
|---|---|---|
| Web | Interface, REST API, live output over WebSocket | 1 or more |
| Worker | Takes jobs from the queue, starts and follows them, stores the output | 1 or more |
| Tasks | Everything short: starts due schedules and drift runs, sends notifications, checks alerts, ends expired approvals and lost jobs. Its own queue, so it never waits for a job | 1 |
| Beat | Clock: tells Tasks every minute what to check | always exactly 1 |
| PostgreSQL | All data, including the encrypted secrets | 1 (or CloudNativePG) |
| Redis | Job queue and live output channel | 1 |
| Job pod | Runs exactly one job, then disappears | 1 per running job |

## One job, step by step

```mermaid
sequenceDiagram
    actor U as User
    participant W as Web
    participant Q as Redis
    participant K as Worker
    participant J as Job (folder or pod)
    U->>W: Start job template
    W->>W: Check permission, survey, audit log
    W->>Q: Queue run
    Q->>K: Run #id
    K->>K: Build spec (repo, inventory, decrypted secrets)
    K->>J: Start with spec
    J->>J: Git clone, install requirements.yml
    J->>J: ansible-playbook
    J-->>K: Output lines (secrets masked)
    K-->>W: Lines to database and WebSocket
    W-->>U: Live output
    J->>J: Delete folder or pod
    K->>K: Status, result per host, notifications, next workflow step
```

Inside the job (folder or pod):

| Path | Content | Deleted after the job |
|---|---|---|
| `repo/` | Git clone of the repository, at the branch or commit | yes |
| `collections/`, `roles/` | Installed from `requirements.yml` | yes |
| `inventory.*` or `tachyon.<plugin>.yml` | Static inventory or plugin configuration | yes |
| Secret volume (pod only) | Spec with secrets, in memory, read-only | yes |

Collections that are baked into the runner image (`deploy/runner-collections.yml`: Proxmox, Azure) stay in the
image and are not downloaded for each job. The build takes them from Ansible Galaxy, or from their official Git
repositories if Galaxy fails (`deploy/runner-collections-git.yml`).

## Data model

```mermaid
erDiagram
    User ||--o{ Membership : has
    Project ||--o{ Membership : has
    Project ||--o{ Repository : has
    Project ||--o{ Inventory : has
    Project ||--o{ Credential : has
    Project ||--o{ Environment : has
    Project ||--o{ Template : has
    Project ||--o{ Workflow : has
    Project ||--o{ Schedule : has
    Project ||--o{ Channel : "notifies via"
    SecretStore |o--o{ Credential : "value from"
    Repository }o--o| Credential : "Git access"
    Inventory }o--o| Repository : "file from"
    Inventory }o--o| Credential : "Proxmox / Azure"
    Template }o--|| Repository : uses
    Template }o--|| Inventory : uses
    Template }o--o{ Credential : "SSH, vault, become, Galaxy"
    Template }o--o| Environment : uses
    Schedule }o--|| Template : starts
    Template ||--o{ Run : "started as"
    Run ||--o{ RunLine : output
    Run ||--o{ HostResult : "result per host"
    Workflow ||--o{ Step : "in order"
    Step }o--o| Template : runs
    Workflow ||--o{ WorkflowRun : "started as"
    WorkflowRun ||--o{ StepRun : has
    StepRun |o--o| Run : "job of the step"
    User ||--o{ ApiToken : owns
```

| Model | Meaning |
|---|---|
| Project | Boundary for everything else; members have one role each (Owner, Maintainer, Operator, Viewer) |
| Credential | Encrypted secret (AES-256-GCM) or a reference to Vault, OpenBao or Azure Key Vault |
| Template | What to run: playbook or role, inventory, credentials, options, survey |
| Run | One execution: status, mode (check or apply), commit, output, copy of the survey answers |
| HostResult | ok, changed, failed, unreachable per host and job; basis of the Hosts page |
| Workflow, Step | Chain of job templates and approvals |
| WorkflowRun, StepRun | One execution of a workflow; settings are copied at start |
| AuditEvent | Who did what and when; never changed, secrets masked |

## Where settings come from

```mermaid
flowchart LR
    E[Environment variable<br>on the server] -->|wins| R[Effective value]
    G[Administration › Settings<br>in the database] -->|if no variable| R
    D[Default] -->|if neither| R
```

Only the values listed in `systemconfig/registry.py` can come from the browser. Everything needed before the
database is reachable, the keys, the domains and how jobs are executed stay on the server.

## Security boundaries

| Boundary | How |
|---|---|
| Between projects | Every query is filtered by project; outsiders get 404 |
| Secrets at rest | AES-256-GCM in PostgreSQL, keys from `TACHYON_ENCRYPTION_KEYS` (rotation possible), never in the database |
| Secrets in the output | Masked before they reach the database or the browser |
| Job and platform | Job pod without access to PostgreSQL, Redis or the Kubernetes API (NetworkPolicy), non-root, read-only root file system |
| Job and user input | Survey answers are passed as `!unsafe`, Ansible does not evaluate Jinja in them |
