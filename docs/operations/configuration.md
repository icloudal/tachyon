# Configuration

Everything here is optional. The commands assume the [installation on k3s](installation-k3s-debian13.md).

## Where settings are made

Most settings are under **Administration › Settings** in the browser and apply at once. A value set on the server with Helm
wins and locks the field. Keys, host names, the database and the way jobs are executed can only be set on the server; all
values are listed in [`values.yaml`](../../deploy/helm/tachyon/values.yaml) and [`.env.example`](../../.env.example).

## Notifications

Channels are added in the project under **Notifications**. Only the hosts of Microsoft Teams and Slack are allowed at first;
add others under **Administration › Settings** (`notifyAllowedHosts`).

| Kind | URL | Payload |
|---|---|---|
| Microsoft Teams | Teams workflow "Post to a channel when a webhook request is received" | Adaptive Card |
| Slack | Incoming webhook (`hooks.slack.com`) | `text` and `attachments` |
| Mattermost | Incoming webhook; add your Mattermost domain to the allowed hosts | same as Slack |
| Own webhook | Any https endpoint on an allowed host, e.g. a SIEM or ticket system | JSON, see below |

Own webhooks receive `{"source": "tachyon", "event": "failed|success|drift|start|approval|alert|backup|test", "title", "text",
"url", "facts": {…}}` plus `run` (`id`, `project`, `template`, `status`, `mode`, `hosts`) or `workflow_run`
(`id`, `project`, `workflow`).

For e-mail, add the SMTP server. Store the password in the secret first:

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p '{"stringData":{"TACHYON_SMTP_PASSWORD":"<password>"}}'
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reset-then-reuse-values \
  --set smtp.host=smtp.example.org --set smtp.port=587 --set smtp.security=starttls \
  --set smtp.from=tachyon@example.org --set smtp.user=tachyon@example.org --set smtp.passwordFromSecret=true
```

`smtp.security` is `starttls` (port 587), `ssl` (port 465) or `none` (only allowed for `localhost`, for example a
local relay).

## Single sign-on with OpenID Connect

Tachyon supports one OIDC provider. The redirect URI to register at the provider is
`https://tachyon.example.org/anmelden/oidc/callback`.

| Provider | Issuer (`oidc.issuer`) | Notes |
|---|---|---|
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant-id>/v2.0` | App registration, platform **Web**, create a client secret. Username claim `preferred_username` (UPN) |
| Keycloak | `https://keycloak.example.org/realms/<realm>` | Confidential client with **Standard flow**. Username claim `preferred_username` |
| GitLab | `https://gitlab.example.org` | Application with scopes `openid profile email`, confidential. Username claim `preferred_username` |

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p '{"stringData":{"TACHYON_OIDC_CLIENT_SECRET":"<client-secret>"}}'
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reset-then-reuse-values \
  --set oidc.issuer=https://login.microsoftonline.com/<tenant-id>/v2.0 --set oidc.clientId=<client-id> \
  --set oidc.name="Microsoft Entra ID" --set oidc.createUsers=true --set oidc.allowedDomains=example.org
```

- **Second factor:** people who sign in via OIDC do not need a Tachyon factor; enforce MFA at the provider (for
  example Conditional Access in Entra ID). Local accounts keep the mandatory Tachyon second factor.
- **[Sensitive changes](../guide/account.md#sensitive-changes):** Tachyon asks the provider for a new sign-in. If the
  provider reports when that happened (`auth_time`), only that time counts. Entra ID does not report it by default; add
  `auth_time` as an optional claim of the ID token.
- **Accounts:** with `createUsers=true` Tachyon creates an account at the first sign-in (only for
  `allowedDomains`, if set). An existing local account with the same name is never taken over; the person gets a
  message to contact an administrator. Project access is still granted in Tachyon under **Members**.

## LDAP and Active Directory

People sign in on the normal login page with their directory account and then confirm their **Tachyon second
factor**, exactly like local accounts. A service account with read access is needed. Only encrypted connections are allowed: `ldaps://` (port 636) or `ldap://` with
STARTTLS.

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p '{"stringData":{"TACHYON_LDAP_BIND_PASSWORD":"<service-account-password>"}}'
# Only if the domain controllers use an internal CA:
sudo k3s kubectl -n tachyon create configmap ldap-ca --from-file=ca.crt=/path/to/internal-ca.crt
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reset-then-reuse-values \
  --set ldap.url=ldaps://dc1.example.org --set ldap.type=ad \
  --set ldap.bindDn="CN=svc-tachyon,OU=Service,DC=example,DC=org" \
  --set ldap.userBase="OU=Users,DC=example,DC=org" \
  --set ldap.requiredGroup="CN=Tachyon-Users,OU=Groups,DC=example,DC=org" \
  --set ldap.caConfigMap=ldap-ca
```

`ldap.type` is `ad` for Active Directory and `generic` for other directories. For `requiredGroup`, a generic directory needs
the `memberOf` overlay.

- Accounts are created at the first sign-in and linked by the stable ID, so renaming the account in the directory
  keeps the link. An existing local account with the same name is never taken over.

## Teams from groups

Under **Administration › Teams**, a team can take its members from a group of the identity provider.

| Group source | Value in the field *Group in the identity provider* | Note |
|---|---|---|
| Microsoft Entra ID | Object ID of the group | Add the *groups* claim in the app registration (Token configuration › Add groups claim) |
| Keycloak | Group name with path, e.g. `/ansible-admins` | Client scope with the mapper *Group Membership*, claim name `groups` |
| LDAP / Active Directory | DN of the group | Direct membership (`memberOf`); nested groups are not resolved |

Members from the group are added and removed at each sign-in; members added by hand stay. The claim name can be
changed under Settings › Single sign-on (*Claim for groups*).

## Secret stores: HashiCorp Vault, OpenBao, Azure Key Vault

Administrators add vaults under **Administration › Secret stores** and release each one for specific projects. In
those projects a credential can then use the vault as its source instead of storing the secret in Tachyon. The
value is read fresh at every job start, passed to the job and never stored or shown.

| Vault | Authentication | Reference in the credential |
|---|---|---|
| HashiCorp Vault / OpenBao, KV v2 | Token or AppRole (role ID + secret ID) | `path/to/secret#key`, for example `tachyon/web/ssh#private_key` in the mount `secret` |
| Azure Key Vault | Service principal (tenant ID, client ID, client secret) with the permission to get secrets | Name of the secret, optionally `/version` |

- Give the vault identity read access **only** to the secrets of the released projects (Vault policy, Key Vault
  RBAC role *Key Vault Secrets User* on the single secrets or a dedicated vault per team).
- Only `https://` addresses are accepted; Azure only `https://NAME.vault.azure.net`. For an internal CA:
  `kubectl -n tachyon create configmap secret-store-ca --from-file=ca.crt=internal-ca.crt` and
  `--set secretStores.caConfigMap=secret-store-ca` (mounted in web and worker).

## Custom credential types

Administrators define their own kinds of credentials under **Administration › Credential types**, for example for a
firewall API. A type has fields (YAML) and injectors that say how the values reach the job:

```yaml
# Fields
- id: url
  label: API URL
- id: token
  label: API token
  secret: true          # stored encrypted, masked in the output
```

```yaml
# Injectors
env:
  FORTI_TOKEN: "{{ token }}"
extra_vars:
  forti_url: "{{ url }}"
```

Create credentials of this type in the project and attach them to a job template under **Other credentials**.

## Webhooks from GitLab and Azure DevOps

A push or a merged merge/pull request starts a job template or a workflow. Create the webhook in the project under
**Webhooks**; URL and secret are shown once.

| Source | Where | Secret |
|---|---|---|
| GitLab | Project › Settings › Webhooks, events *Push* and/or *Merge request* | Field *Secret token* (header `X-Gitlab-Token`) |
| Azure DevOps | Project settings › Service hooks › Web Hooks, *Code pushed* or *Pull request merge attempted* | Basic authentication: any user, secret as password (or header `X-Tachyon-Token`) |

1. GitLab or Azure DevOps must reach `https://<tachyon>/hooks/…`. For Azure DevOps Services (cloud) this means the
   address must be reachable from the internet; restrict `/hooks/` at the firewall or reverse proxy to the source
   addresses if possible.
2. The list of webhooks shows the last calls with their result.

## Provisioning callback

A new host can fetch its configuration itself. On the job template page, **Provisioning callback › Switch on callback** shows
a URL and a key once (only a hash is stored). The host calls:

```bash
curl -fsS -X POST -H "X-Tachyon-Key: <key>" https://tachyon.example.org/callback/<uuid>
```

Tachyon finds the host by its IP address in the static inventory of the job template and starts the template only for it.
Behind another reverse proxy, set `TACHYON_TRUSTED_PROXIES`, so that the real address arrives.

## Collections and roles from requirements.yml

Job pods install `collections/requirements.yml`, `roles/requirements.yml` and `requirements.yml` from the
repository before the playbook runs. They need HTTPS (port 443) to `galaxy.ansible.com` or to your own Galaxy or
Automation Hub, and Git for roles from Git. Port 443 is open for job pods by default (`runs.egressPorts`).

For Red Hat Automation Hub or your own Galaxy server with a token, create a credential of the kind **Galaxy /
Automation Hub token** (server URL, for Red Hat also the SSO URL, and the token) and choose it in the job template
under **Galaxy / Automation Hub**. Without internet access,
switch off **Install dependencies** in the job template and bake the collections into your own runner image instead.

Installed collections are reused for 24 hours (**Administration › Settings › Jobs**, `0` switches the cache off). If job pods
run on several nodes, the cache volume needs `ReadWriteMany`.

## Dynamic inventories (Proxmox VE, Azure)

An inventory of the kind **Dynamic** asks Proxmox VE or Azure for the hosts at the start of every job, so new VMs
are included without editing anything. Tachyon writes the plugin configuration to a file in the job and passes the
credential only as environment variables; secrets in the configuration and lookups are rejected.

1. Create a credential:
   - **Proxmox API token:** API user (`ansible@pve`), token ID (`tachyon`) and the token secret. Give the token
     read rights only, for example the role `PVEAuditor` on `/`. The plugin documentation notes that a token with
     privilege separation needs its own permissions.
   - **Azure service principal:** tenant ID, client ID, subscription ID and the client secret. The role **Reader**
     on the subscription or the resource groups is enough to list VMs.
2. Create an inventory, kind **Dynamic**, choose the source and the credential. An example configuration is
   filled in; adjust `url` (Proxmox) or the resource groups (Azure).
3. Add the SSH host keys of the VMs under **Edit**. The host key scan works for static inventories and files from a repository, not for dynamic ones.

The runner image contains `community.proxmox` and `azure.azcollection` (`deploy/runner-collections.yml`). The
Azure packages add about 800 MB; build with `--build-arg WITH_AZURE=false` if you only need Proxmox. Job pods may
reach port 8006 (Proxmox API) and 443 (Azure) by default (`runs.egressPorts`). If the source cannot be reached, the
job fails instead of running against no hosts.

## Runner profiles (where jobs run)

**Administration › Runner profiles** (administrators only) decide where the jobs of selected projects run in Kubernetes:

```mermaid
flowchart LR
  P[Project] -->|runner profile| J[Job pod]
  J -->|nodeSelector, tolerations| N[Nodes, e.g. DMZ]
  J -->|labels tachyon/project, tachyon/runner-profile| NP[Your NetworkPolicies]
```

1. Label and taint the nodes, for example `kubectl label node dmz-1 tachyon/zone=dmz` and
   `kubectl taint node dmz-1 dmz=true:NoSchedule`.
2. Create a profile with `nodeSelector` `tachyon/zone: dmz` and a toleration `- key: dmz, operator: Exists,
   effect: NoSchedule`; optionally own CPU and memory limits.
3. Tick the projects. Projects without a profile run on all nodes with the limits from the settings.

Job pods carry the labels `tachyon/project` and `tachyon/runner-profile`, so you can write NetworkPolicies per
project or profile.

## Ad hoc commands

The allowed modules come from
`TACHYON_ADHOC_MODULES` (comma-separated). Default: `ping, setup, command, shell, service, systemd_service,
package, apt, dnf, user, group, reboot` and the Windows counterparts. To allow fewer modules, for example without
`shell` and `command`: `--set adhocModules="ping\,setup\,service\,systemd_service\,package\,apt\,dnf"`.

## Monitoring with Prometheus

`/metrics` delivers job figures in the Prometheus text format. It is off until a token is set, either under
**Administration › Settings › Monitoring** or in the secret (`TACHYON_METRICS_TOKEN`, at least 32 characters):

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p "{\"stringData\":{\"TACHYON_METRICS_TOKEN\":\"$(openssl rand -hex 32)\"}}"
```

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

Example alert: `increase(tachyon_jobs_finished_total{status="failed"}[1h]) > 3`.

## Many people at the same time

Each web process opens at most 10 database connections (`TACHYON_DB_POOL`), so a rush makes pages slower instead of
failing. One copy of the web pod has 3 processes. With more than two copies, raise `max_connections` of PostgreSQL first.
