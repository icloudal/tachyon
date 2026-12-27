# Configuration

Everything here is optional. The examples use `tachyon.example.org` as the address of Tachyon.

## Where settings are made

| What | Where |
|---|---|
| E-mail, single sign-on, Active Directory, limits for jobs, monitoring, allowed targets | **Administration › Settings** in the browser |
| Time and number of backups, copies outside the server | **Administration › Backups**, see [Backups](backups.md) |
| Runner profiles, secret stores, credential types | **Administration**, group **Building blocks** |
| Address, keys, database, ports, number of copies | [On the server](#settings-on-the-server) with Helm |

Start in the browser. The ⓘ next to a field explains it, and changes apply at once. The settings in the browser can also be
set on the server. A value from the server wins and locks the field in the browser.

## E-mail (SMTP)

Needed for notifications by e-mail.

| Field | Example |
|---|---|
| **Server** | `smtp.example.org` |
| **Port** | Empty. Tachyon takes 587, or 465 with `ssl` |
| **Encryption** | `starttls` (port 587) or `ssl` (port 465). `none` is only allowed with `localhost` |
| **User**, **Password** | The mail account. Empty if the server needs no sign-in |
| **Sender** | `tachyon@example.org`. The server must allow this address |

Save, then click **Test e-mail to me**. After that, add a channel in a project:
[Notifications](../guide/automation.md#notifications).

> [!NOTE]
> Microsoft 365 is switching off sending with user and password by default,
> [starting at the end of January 2027](https://techcommunity.microsoft.com/blog/exchange/reminder-smtp-auth-basic-authentication-will-be-disabled-by-default-soon/4583078).
> Use a mail server or relay of your own, or send to Microsoft Teams instead.

## Single sign-on

People sign in with their company account. Tachyon supports one provider with OpenID Connect.

**1. Register Tachyon at the provider.** The redirect address is `https://tachyon.example.org/login/oidc/callback`.

| Provider | What to choose there |
|---|---|
| **Microsoft Entra ID** | *App registrations › New registration*, platform **Web**. Then create a client secret under *Certificates & secrets* |
| **Keycloak** | A client of the type *OpenID Connect* with *Client authentication* and *Standard flow* |
| **GitLab** | An application with the scopes `openid`, `profile` and `email`, *Confidential* switched on |

**2. Fill in the card Single sign-on** under **Administration › Settings**:

| Field | Example |
|---|---|
| **Name on the sign-in button** | `Microsoft` |
| **Issuer** | Entra ID: `https://login.microsoftonline.com/<tenant-id>/v2.0`<br>Keycloak: `https://keycloak.example.org/realms/<realm>`<br>GitLab: `https://gitlab.example.org` |
| **Client ID**, **Client secret** | From step 1 |
| **Allowed e-mail domains** | `example.org` |
| **Create accounts on first sign-in** | **Yes**. With **No**, only people who have signed in this way before can sign in |

The other fields can stay empty.

**3. Try it** in a private window, then give the person a role in a project.

- **Existing accounts** are not taken over. If the user name is already used in Tachyon, the person gets a message. Rename or lock
  the old account first.
- **Second factor:** Tachyon does not ask for one here. Require it at the provider, for example with Conditional Access in Entra ID.
- **[Sensitive changes](../guide/account.md#sensitive-changes)** ask the provider for a new sign-in. Entra ID only reports the time of
  the sign-in if you add `auth_time` as an optional claim of the ID token.
- **Teams** can take their members from groups of the provider: [Teams](../guide/administration.md#teams).

## LDAP and Active Directory

People enter their Windows account on the normal sign-in page and then confirm the second factor of Tachyon. You need a service
account that may only read.

| Field | Example for Active Directory |
|---|---|
| **Type** | `ad`. For OpenLDAP, 389 DS or FreeIPA `generic` |
| **URL** | `ldaps://dc01.example.org` |
| **CA certificate (PEM)** | The certificate of your internal CA, if the domain controller uses one |
| **Service account (bind DN)** | `CN=svc-tachyon,OU=Service,DC=example,DC=org` |
| **Service account password** | Its password |
| **User search base** | `OU=Users,DC=example,DC=org` |
| **Only members of this group (DN)** | `CN=Tachyon-Users,OU=Groups,DC=example,DC=org`. Empty: everybody in the search base |

- Only encrypted connections are allowed: `ldaps://` (port 636), or `ldap://` with **StartTLS**.
- The group for the sign-in also counts members of nested groups in Active Directory. [Teams](../guide/administration.md#teams) only
  use direct members.
- Accounts are created at the first sign-in. A later change of the name in the directory does no harm. An existing local account
  with the same name is not taken over.

## Jobs

| Field | Default | Effect |
|---|---|---|
| **Allowed ad hoc modules** | `ping`, `setup`, `command`, `shell`, `service`, `apt`, `dnf` and others | Take out `command` and `shell` to forbid free commands |
| **CPU per job pod** | `1` | `1` is one core, `500m` half a core |
| **Memory per job pod** | `1Gi` | More for many servers at the same time. Too little and the job is stopped |
| **Cache for requirements.yml (hours)** | `24` | Installed collections are used again for this long. `0`: install for every job |
| **Delete job output after (days)**, **Delete jobs after (days)** | `0` = never | [What is a good value](backups.md#old-jobs) |

## Monitoring with Prometheus

`/metrics` delivers job figures in the Prometheus text format. It is off until **Token for /metrics** is set. Create one with at
least 32 characters:

```bash
openssl rand -hex 32
```

In Prometheus, the file `tachyon-token` contains the same token:

```yaml
scrape_configs:
  - job_name: tachyon
    scheme: https
    metrics_path: /metrics
    authorization: {credentials_file: /etc/prometheus/tachyon-token}
    static_configs: [{targets: ["tachyon.example.org"]}]
```

| Metric | Type | Meaning |
|---|---|---|
| `tachyon_jobs_running`, `tachyon_jobs_queued` | gauge | jobs running or waiting now |
| `tachyon_jobs_finished_total{project,status}` | counter | finished jobs (success, failed, error, canceled) |
| `tachyon_job_duration_seconds_sum/_count{project}` | counter | runtime of finished jobs, for averages |
| `tachyon_approvals_waiting` | gauge | workflow steps waiting for approval |
| `tachyon_backup_last_success_seconds`, `tachyon_backup_ok` | gauge | time of the last backup, 0 if the last automatic one failed |
| `tachyon_backup_copy_last_success_seconds{target}`, `tachyon_backup_copy_ok{target}` | gauge | the same for every backup target |
| `tachyon_info{version}` | gauge | running version |

Example of an alert rule: `increase(tachyon_jobs_finished_total{status="failed"}[1h]) > 3`.

## Allowed targets

| Field | Example | Empty means |
|---|---|---|
| **Git servers** | `gitlab.example.org, github.com` | Every Git server is allowed |
| **Allowed targets for webhook notifications** | `logic.azure.com, api.powerplatform.com, hooks.slack.com, chat.example.org` | Only Microsoft Teams and Slack |

If you enter a domain for webhooks, your list replaces the default: include the ones of Teams (`logic.azure.com`,
`api.powerplatform.com`) and Slack (`hooks.slack.com`) if you use them. Subdomains are included.

## Secret stores

**Administration › Secret stores** connects HashiCorp Vault, OpenBao or Azure Key Vault and releases it for certain projects. A
credential in those projects can then use the vault as its source. The value is read fresh for every job and never stored in Tachyon.

| Vault | Authentication | Reference in the credential |
|---|---|---|
| HashiCorp Vault, OpenBao (KV v2) | Token, or AppRole with role ID and secret ID | `path/to/secret#key`, for example `tachyon/web/ssh#private_key` |
| Azure Key Vault | Service principal with the right to read secrets | Name of the secret, optionally `/version` |

- Give this access **only** to the secrets of the released projects.
- Only `https://` addresses are accepted, for Azure only `https://NAME.vault.azure.net`.
- For a vault with a certificate of your internal CA, store the CA [on the server](#internal-ca) first.

## Runner profiles

**Administration › Runner profiles** decides on which Kubernetes nodes the jobs of certain projects run, for example only in the DMZ:

```mermaid
flowchart LR
  P[Project] -->|runner profile| J[Job pod]
  J -->|nodeSelector, tolerations| N[Nodes, e.g. DMZ]
  J -->|labels tachyon/project, tachyon/runner-profile| NP[Your NetworkPolicies]
```

1. Mark the nodes: `kubectl label node dmz-1 tachyon/zone=dmz` and `kubectl taint node dmz-1 dmz=true:NoSchedule`.
2. Create a profile with the nodeSelector `tachyon/zone: dmz` and the toleration `- {key: dmz, operator: Exists, effect: NoSchedule}`.
   You can also give it its own limits for CPU and memory.
3. Tick the projects. Projects without a profile run on all nodes.

Job pods carry the labels `tachyon/project` and `tachyon/runner-profile`, so you can write NetworkPolicies per project or profile.

## Settings on the server

All values with an explanation are in [`values.yaml`](../../deploy/helm/tachyon/values.yaml). Change them with `helm upgrade`, the
others stay as they are:

```bash
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reset-then-reuse-values \
  --set runs.maxParallel=3
```

| Value | Default | Effect |
|---|---|---|
| `runs.maxParallel` | `1` | Jobs at the same time |
| `runs.egressPorts` | SSH, HTTPS, WinRM, Proxmox | [Ports that jobs may reach](#ports-that-jobs-may-reach) |
| `web.replicas`, `worker.replicas` | `1` | [More copies](installation-k3s-debian13.md#high-availability-more-copies) |

### Ports that jobs may reach

Jobs reach the ports 22, 443, 5985, 5986 and 8006 (Proxmox VE), nothing else. If SSH or your Git server listens on another port, add
it to the list:

```bash
--set "runs.egressPorts={22,443,2222,5985,5986,8006}"
```

### Passwords

Passwords belong in the Kubernetes secret, not in the values:

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge -p '{"stringData":{"TACHYON_SMTP_PASSWORD":"<password>"}}'
```

| Setting | Values | Name in the secret |
|---|---|---|
| E-mail | `smtp.host`, `smtp.port`, `smtp.security`, `smtp.from`, `smtp.user`, `smtp.passwordFromSecret=true` | `TACHYON_SMTP_PASSWORD` |
| Single sign-on | `oidc.issuer`, `oidc.clientId`, `oidc.name`, `oidc.createUsers`, `oidc.allowedDomains` | `TACHYON_OIDC_CLIENT_SECRET` |
| LDAP | `ldap.url`, `ldap.type`, `ldap.bindDn`, `ldap.userBase`, `ldap.requiredGroup`, `ldap.caConfigMap` | `TACHYON_LDAP_BIND_PASSWORD` |
| Monitoring | – | `TACHYON_METRICS_TOKEN` |

Running pods do not notice a new password by themselves. If you change nothing else with `helm upgrade`, restart them:

```bash
sudo k3s kubectl -n tachyon rollout restart deploy/tachyon-web deploy/tachyon-worker deploy/tachyon-tasks deploy/tachyon-beat
```

### Internal CA

For secret stores, and for LDAP if you do not enter the certificate in the browser:

```bash
sudo k3s kubectl -n tachyon create configmap internal-ca --from-file=ca.crt=/path/to/internal-ca.crt
```

Then set `secretStores.caConfigMap=internal-ca` or `ldap.caConfigMap=internal-ca` with `helm upgrade`.

### Collections without internet access

Jobs install `requirements.yml` over HTTPS from `galaxy.ansible.com` or your own server. Without internet access, add the collections
to `deploy/runner-collections.yml`, build your own runner image and switch off **Install dependencies** in the job templates. If job
pods run on several nodes, the cache needs a volume with `ReadWriteMany` (`runs.requirementsCache.accessMode`).

The packages for Azure add about 800 MB to this image. Without Azure, build it with `--build-arg WITH_AZURE=false`.

### Many people at the same time

Each web process opens at most 10 database connections (`TACHYON_DB_POOL`), so a rush makes pages slower instead of
failing. One copy of the web pod has 3 processes. With more than two copies, raise `max_connections` of PostgreSQL first.
