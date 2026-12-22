# Install Tachyon on k3s (Debian 13 "trixie")

This guide installs Tachyon on a single Debian 13 server with k3s. All commands come from the official guides of
k3s, Helm and cert-manager (links at the end). Commands with `sudo` change the system, all others only read.

Time needed: about one hour. Requirements:

- Debian 13 with sudo rights, at least 2 CPU and 2 GB RAM (k3s); for Tachyon 4 CPU and 8 GB are recommended
- A DNS name for Tachyon (for example `tachyon.example.org`) that points to the server's IP address
- For a Let's Encrypt certificate, ports 80 and 443 must be reachable from the internet.
  Internal network only? See [Without Let's Encrypt](#without-lets-encrypt-internal-network-only)
- The container images: either the prebuilt images from the GitHub Container Registry, your own registry
  (for example the GitLab Container Registry) or an import directly on the server

## 1. Update the system

```bash
sudo apt-get update && sudo apt-get -y full-upgrade
sudo apt-get install -y curl gpg ufw
```

## 2. Firewall (ufw)

With ufw enabled, k3s needs rules for the pod and the service network. Allow the Kubernetes port 6443 only from
your admin network, never from the internet. Replace `192.0.2.0/24` with your admin network:

```bash
sudo ufw default deny incoming
sudo ufw allow from 192.0.2.0/24 to any port 22 proto tcp     # SSH only from the admin network
sudo ufw allow 80/tcp                                         # HTTP (Let's Encrypt, redirect)
sudo ufw allow 443/tcp                                        # HTTPS
sudo ufw allow from 192.0.2.0/24 to any port 6443 proto tcp   # Kubernetes API only internally
sudo ufw allow from 10.42.0.0/16 to any                       # Pods
sudo ufw allow from 10.43.0.0/16 to any                       # Services
sudo ufw enable
```

## 3. Install k3s

Turn on encryption of Kubernetes secrets before k3s starts for the first time (later it only works with a
restart). Every command line option of k3s corresponds to a key in `/etc/rancher/k3s/config.yaml`:

```bash
sudo mkdir -p /etc/rancher/k3s
printf 'secrets-encryption: true\n' | sudo tee /etc/rancher/k3s/config.yaml
```

Download the install script, read it, then run it (instead of piping it unchecked into a shell):

```bash
curl -sfL https://get.k3s.io -o install-k3s.sh
less install-k3s.sh
sudo sh install-k3s.sh
```

Check:

```bash
sudo k3s kubectl get nodes          # status "Ready"
sudo k3s secrets-encrypt status     # Encryption Status: Enabled
```

The kubeconfig file is `/etc/rancher/k3s/k3s.yaml` and is readable only by root. Keep it that way: all `kubectl`
and `helm` commands below run with `sudo`, and Helm gets the file through `KUBECONFIG`.

## 4. Install Helm

Install Helm from the official Debian package repository. The exact commands, including the check of the signing
key fingerprint (`DDF78C3E6EBB2D2CC223C95C62BA89D07698DBC6`), are on https://helm.sh/docs/intro/install/ under
"From Apt (Debian/Ubuntu)". Then:

```bash
helm version
```

## 5. cert-manager (certificates from Let's Encrypt)

```bash
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm install cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --version v1.22.0 --namespace cert-manager --create-namespace --set crds.enabled=true
sudo k3s kubectl -n cert-manager get pods      # all "Running"
```

## 6. Container images

**Option A: prebuilt images.** Every release is published to the GitHub Container Registry as
`ghcr.io/<owner>/tachyon` and `ghcr.io/<owner>/tachyon-runner` (replace `<owner>` with the GitHub user or
organization of the repository). Use them directly in step 8.

**Option B: build your own.** On a machine with Docker, in the Tachyon folder (adjust the registry address):

```bash
docker build -f deploy/Dockerfile        -t registry.example.org/infra/tachyon:0.1.0 .
docker build -f deploy/Dockerfile.runner -t registry.example.org/infra/tachyon-runner:0.1.0 .
docker push registry.example.org/infra/tachyon:0.1.0
docker push registry.example.org/infra/tachyon-runner:0.1.0
```

Without a registry: save the images as a file (`docker save … -o tachyon.tar`), copy it to the server and import
it with `sudo k3s ctr images import tachyon.tar`. Then set `image.pullPolicy=Never`.

## 7. Create the secrets

You create the secrets yourself; the Helm chart deliberately does not. The values are generated randomly and
never displayed:

```bash
sudo k3s kubectl create namespace tachyon
sudo k3s kubectl -n tachyon create secret generic tachyon-secrets \
  --from-literal=DJANGO_SECRET_KEY="$(openssl rand -base64 64 | tr -d '\n')" \
  --from-literal=DB_PASSWORD="$(openssl rand -base64 32 | tr -d '\n=/+')" \
  --from-literal=TACHYON_ENCRYPTION_KEYS="k1:$(openssl rand -base64 32 | tr -d '\n')"
```

**Important:** also store `TACHYON_ENCRYPTION_KEYS` in a safe place right away (for example the team's password
vault). Without this key, neither the stored credentials nor the encrypted backups can be restored:

```bash
sudo k3s kubectl -n tachyon get secret tachyon-secrets -o jsonpath='{.data.TACHYON_ENCRYPTION_KEYS}' | base64 -d; echo
```

## 8. Install Tachyon

```bash
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm install tachyon deploy/helm/tachyon -n tachyon \
  --set host=tachyon.example.org \
  --set tls.email=admin@example.org \
  --set image.repository=ghcr.io/<owner>/tachyon \
  --set runnerImage.repository=ghcr.io/<owner>/tachyon-runner \
  --set gitAllowedHosts="gitlab.example.org\,dev.azure.com"
sudo k3s kubectl -n tachyon get pods     # web, worker, postgres, redis "Running"
```

With your own registry (option B), use its addresses for `image.repository` and `runnerImage.repository`.

Create the first administrator:

```bash
sudo k3s kubectl -n tachyon exec -it deploy/tachyon-web -- python manage.py createsuperuser
```

Then open https://tachyon.example.org. At the first sign-in Tachyon asks you to register a second factor
(security key such as a YubiKey, or an authenticator app).

### Notifications (optional)

Microsoft Teams needs nothing on the server: in Teams, open the channel, choose **Workflows › Post to a channel
when a webhook request is received**, copy the URL and paste it in Tachyon under **Project › Notifications**.
The URL is stored encrypted. Only hosts under `logic.azure.com`, `api.powerplatform.com` and `hooks.slack.com` are
accepted (`notifyAllowedHosts`, also under **Administration › Settings**), so the URL cannot point into your internal
network.

| Kind | URL | Payload |
|---|---|---|
| Microsoft Teams | Teams workflow «Post to a channel when a webhook request is received» | Adaptive Card |
| Slack | Incoming webhook (`hooks.slack.com`) | `text` and `attachments` |
| Mattermost | Incoming webhook; add your Mattermost domain to the allowed hosts | same as Slack |
| Own webhook | Any https endpoint on an allowed host, e.g. a SIEM or ticket system | JSON, see below |

Events per channel: job failed, job successful, drift detected, job started, approval needed in a workflow.
Own webhooks receive `{"source": "tachyon", "event": "failed|success|drift|start|approval|test", "title", "text",
"url", "facts": {…}}` plus `run` (`id`, `project`, `template`, `status`, `mode`, `hosts`) or `workflow_run`
(`id`, `project`, `workflow`).

For e-mail, add the SMTP server. Store the password in the secret first:

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p '{"stringData":{"TACHYON_SMTP_PASSWORD":"<password>"}}'
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values \
  --set smtp.host=smtp.example.org --set smtp.port=587 --set smtp.security=starttls \
  --set smtp.from=tachyon@example.org --set smtp.user=tachyon@example.org --set smtp.passwordFromSecret=true
```

`smtp.security` is `starttls` (port 587), `ssl` (port 465) or `none` (only allowed for `localhost`, for example a
local relay). Every channel has a **Send test message** button.

### Single sign-on with OpenID Connect (optional)

Tachyon supports one OIDC provider. The redirect URI to register at the provider is
`https://tachyon.example.org/anmelden/oidc/callback`. Tachyon uses the authorization code flow with PKCE (S256)
and a nonce, and checks signature, issuer, audience and expiry of the ID token.

| Provider | Issuer (`oidc.issuer`) | Notes |
|---|---|---|
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant-id>/v2.0` | App registration, platform **Web**, create a client secret. Username claim `preferred_username` (UPN) |
| Keycloak | `https://keycloak.example.org/realms/<realm>` | Confidential client with **Standard flow**. Username claim `preferred_username` |
| GitLab | `https://gitlab.example.org` | Application with scopes `openid profile email`, confidential. Username claim `preferred_username` |

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p '{"stringData":{"TACHYON_OIDC_CLIENT_SECRET":"<client-secret>"}}'
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values \
  --set oidc.issuer=https://login.microsoftonline.com/<tenant-id>/v2.0 --set oidc.clientId=<client-id> \
  --set oidc.name="Microsoft Entra ID" --set oidc.createUsers=true --set oidc.allowedDomains=example.org
```

- **Second factor:** people who sign in via OIDC do not need a Tachyon factor; enforce MFA at the provider (for
  example Conditional Access in Entra ID). Local accounts keep the mandatory Tachyon second factor.
- **Accounts:** with `createUsers=true` Tachyon creates an account at the first sign-in (only for
  `allowedDomains`, if set). An existing local account with the same name is never taken over; the person gets a
  message to contact an administrator. Project access is still granted in Tachyon under **Members**.
- If the username claim is missing in the ID token (older GitLab versions), Tachyon reads it from the userinfo
  endpoint, but only if its `sub` matches the ID token.

### LDAP or Active Directory (optional)

People sign in on the normal login page with their directory account and then confirm their **Tachyon second
factor**, exactly like local accounts. Tachyon searches the user with a read-only service account, then binds as
the user to check the password. Only encrypted connections are allowed: `ldaps://` (port 636) or `ldap://` with
STARTTLS.

```bash
sudo k3s kubectl -n tachyon patch secret tachyon-secrets --type merge \
  -p '{"stringData":{"TACHYON_LDAP_BIND_PASSWORD":"<service-account-password>"}}'
# Only if the domain controllers use an internal CA:
sudo k3s kubectl -n tachyon create configmap ldap-ca --from-file=ca.crt=/path/to/internal-ca.crt
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values \
  --set ldap.url=ldaps://dc1.example.org --set ldap.type=ad \
  --set ldap.bindDn="CN=svc-tachyon,OU=Service,DC=example,DC=org" \
  --set ldap.userBase="OU=Users,DC=example,DC=org" \
  --set ldap.requiredGroup="CN=Tachyon-Users,OU=Groups,DC=example,DC=org" \
  --set ldap.caConfigMap=ldap-ca
```

| `ldap.type` | Default filter | Stable ID |
|---|---|---|
| `ad` | `(&(objectClass=user)(sAMAccountName={username}))`, nested groups for `requiredGroup` | `objectGUID` |
| `generic` | `(&(objectClass=person)(uid={username}))`, needs the `memberOf` overlay for `requiredGroup` | `entryUUID` |

- Accounts are created at the first sign-in and linked by the stable ID, so renaming the account in the directory
  keeps the link. An existing local account with the same name is never taken over.
- Disabled accounts in AD cannot bind and therefore cannot sign in. Wrong passwords count towards the normal
  Tachyon lockout.
- The service account only needs read access to the user objects.

### External secrets: HashiCorp Vault, OpenBao, Azure Key Vault (optional)

Administrators add vaults under **Administration › Secret stores** and release each one for specific projects. In
those projects a credential can then use the vault as its source instead of storing the secret in Tachyon. The
value is read fresh at every job start, passed to the job and never stored or shown.

| Vault | Authentication | Reference in the credential |
|---|---|---|
| HashiCorp Vault / OpenBao, KV v2 | Token or AppRole (role ID + secret ID; the token from the AppRole login is revoked after reading) | `path/to/secret#key`, for example `tachyon/web/ssh#private_key` in the mount `secret` |
| Azure Key Vault | Service principal (tenant ID, client ID, client secret) with the permission to get secrets | Name of the secret, optionally `/version` |

- Give the vault identity read access **only** to the secrets of the released projects (Vault policy, Key Vault
  RBAC role *Key Vault Secrets User* on the single secrets or a dedicated vault per team).
- Only `https://` addresses are accepted; Azure only `https://NAME.vault.azure.net`. For an internal CA:
  `kubectl -n tachyon create configmap secret-store-ca --from-file=ca.crt=internal-ca.crt` and
  `--set secretStores.caConfigMap=secret-store-ca` (mounted in web and worker).
- **Test authentication** in the list checks the login (Vault: `token/lookup-self`, Azure: token request).
- If the vault cannot be reached when a job starts, the job ends with a runner error that names the vault and the
  HTTP status, never the secret.

## 9. Verify the isolation

A test pod in the jobs namespace must not reach the database. An error (timeout) is expected:

```bash
sudo k3s kubectl -n tachyon-runs run nettest --rm -it --restart=Never \
  --image=busybox:1.37 --overrides='{"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"nettest","image":"busybox:1.37","command":["nc","-zv","-w","5","tachyon-postgres.tachyon.svc.cluster.local","5432"],"securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}'
```

## 10. Updates and backups

- **Update Tachyon:** `helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values --set image.tag=… --set runnerImage.tag=…`
  (the database migration runs automatically)
- **Update k3s:** run the install script again, take a backup first
- **Backups:** a CronJob creates an encrypted database backup (AES-256-GCM) once a day at the time set under **Administration › Backups › Automatic backup** (default 02:17; the CronJob checks every 15 minutes) in the volume
  `tachyon-backups` and keeps the latest 10 (`postgres.backup.schedule` and `postgres.backup.keep`). Administrators
  see, download, create and restore backups under **Administration › Backups**. Restoring needs the same
  `TACHYON_ENCRYPTION_KEYS`.
- Copy backups off the server regularly as well
- **Restore on a new server:** install Tachyon with the same `TACHYON_ENCRYPTION_KEYS`, then copy the file into the
  backup volume and restore it. No user is needed for this; an empty database is fine:

  ```bash
  WEB=$(sudo k3s kubectl -n tachyon get pod -l app.kubernetes.io/name=tachyon-web -o jsonpath='{.items[0].metadata.name}')
  sudo k3s kubectl -n tachyon cp tachyon-20261222-021700.tbk "$WEB":/var/lib/tachyon/backups/
  sudo k3s kubectl -n tachyon exec -it "$WEB" -- python manage.py tachyon_restore tachyon-20261222-021700.tbk
  sudo k3s kubectl -n tachyon rollout restart deploy/tachyon-web deploy/tachyon-worker deploy/tachyon-beat
  ```

  The restore replaces everything in one transaction and runs the migrations afterwards, so a backup of an older version
  works too. If the database is not empty, a safety backup is created first.
- **Dashboards:** **+** next to the tabs creates a personal dashboard from a template (up to 20 per user, 24 widgets each), each one is a tab. A dashboard only shows data of projects the user can see at that moment,
  also when it is shared with a project or a team. The play button starts a slideshow in the window; it waits while the mouse
  is over the dashboard. For a wall screen open a dashboard with `?tv=1`, or with `?tv=slides` to rotate through all of them (time per dashboard under **In the slideshow**, or the same for all with `&sek=20`); a session ends after 8 hours, then someone has to sign in again.
- **Passing on dashboards:** the download button saves layout and settings as JSON (no measured values, but the text of notes);
  load the file under **+ › Load from file**. Projects are matched by their short name.
- **Alerts:** **Project › Notifications** watches a number such as the success rate. The beat process checks every five
  minutes and only sends a message when an alert starts or recovers.
- **Retention:** **Administration › Settings › Jobs** deletes job output and whole jobs after a number of days, every night
  at 03:37. The default is never. The latest check mode and Apply job of each template and the audit log are always kept.
- **Maintenance windows:** under **Schedules**, owners define blocked periods (no Apply) or maintenance windows (Apply only
  then), weekly or once, for all or some inventories. They apply to starts by hand, API, schedule, workflow, webhook,
  callback and ad hoc. Scheduled Apply jobs that fall into a blocked period are skipped, not made up for. A running job is not
  stopped when a blocked period begins. In an emergency an owner can switch the window off; this is recorded in the audit log.
- **Lost jobs:** a running job reports every 15 seconds. If a worker crashes, the job ends as an error after about three
  minutes and its pod is deleted; jobs that disappeared from the queue are queued again.
- **Schedules:** the form suggests common times and shows the next three runs of a cron expression. The pod `tachyon-beat` (Celery Beat) checks every minute which schedules are due. It always runs
  exactly once (`replicas: 1`, `Recreate`); the workers can be scaled independently. Database backups stay with
  the CronJob (`TACHYON_BEAT_BACKUP=false` in the ConfigMap)

## Collections and roles (requirements.yml)

Job pods install `collections/requirements.yml`, `roles/requirements.yml` and `requirements.yml` from the
repository before the playbook runs. They need HTTPS (port 443) to `galaxy.ansible.com` or to your own Galaxy or
Automation Hub, and Git for roles from Git. Port 443 is open for job pods by default (`runs.egressPorts`).

For Red Hat Automation Hub or your own Galaxy server with a token, create a credential of the kind **Galaxy /
Automation Hub token** (server URL, for Red Hat also the SSO URL, and the token) and choose it in the job template
under **Galaxy / Automation Hub**. Tachyon then sets `ANSIBLE_GALAXY_SERVER_LIST` to this server first and
`galaxy.ansible.com` second, only for `ansible-galaxy`; the playbook never sees the token. Without internet access,
switch off **Install dependencies** in the job template and bake the collections into your own runner image instead.

**Cache:** after a fresh installation the job pod copies the collections and roles into a cache volume
(`tachyon-runner-cache` in the jobs namespace, `runs.requirementsCache`) and reports a SHA-256 checksum to Tachyon.
The next job of the same project with the same requirement files, Galaxy server and ansible-core version copies the
entry back and uses it only if the copy has exactly that checksum; otherwise it installs again. Entries are reused
for 24 hours by default (**Administration › Settings › Jobs**, `0` switches the cache off). Pinned versions in
`requirements.yml` keep the cache meaningful; unpinned ones are refreshed when the entry expires. If job pods run on
several nodes, the volume needs `ReadWriteMany`.

```mermaid
flowchart LR
  A[Job starts] --> B{Entry for this key<br/>and checksum known?}
  B -- no --> D[ansible-galaxy install] --> E[Copy to cache, report checksum] --> F[Playbook]
  B -- yes --> C[Copy entry, hash the copy] --> G{Checksum matches?}
  G -- yes --> F
  G -- no --> D
```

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

For local tests without Kubernetes, install the collections into the virtual environment:

```bash
.venv/bin/ansible-galaxy collection install -r deploy/runner-collections.yml
.venv/bin/pip install -r ~/.ansible/collections/ansible_collections/azure/azcollection/requirements.txt  # only for Azure
```

## Repository content and structure

**Resources › Repositories › folder icon** (role Operator or higher) shows the branch as Tachyon will use it:

1. **Files:** the whole tree; a click shows the file (read-only). Files encrypted with Ansible Vault are marked
   and not shown.
2. **Check:** for every playbook, Tachyon resolves each role with the same search paths as the job and reports
   roles that will not be found, `ansible.cfg` paths outside the repository (ignored), settings Tachyon sets
   itself, and `ansible.cfg` files in subfolders (not read).
3. **Structure:** playbooks with their roles (green: found, amber: must come from the runner image, red: missing),
   requirements, collections and roles in the repository, inventories, `group_vars`/`host_vars`.

Nothing from the repository is executed: Tachyon clones without checkout and only reads files. The result is
kept for five minutes; **Reload** fetches the branch again. The connection status in the list shows the last
check; hover over it for the message.

The job template form uses the same data: it offers playbooks, roles, task files and tags of the chosen repository
and the groups and hosts of the chosen inventory, and it rejects a playbook, role or task file that does not exist in
the branch. If a file is missing, the branch is read once more first, so a fresh push is found.

**ansible-lint** checks the whole repository (playbooks, roles, inventories and other YAML files of the branch) from the
repository view; a click on a finding opens the file at the line. It runs as its own job in the runner image, because it
loads plugins from the repository, but it gets no hosts, SSH keys or vault password. Rules and excluded folders (`exclude_paths`) are set in
`.ansible-lint`.
Private collections that need a token are not installed for the check.

**Submodules and Git LFS** are switched on per repository. Submodules must be on the same Git server, because only that
server gets the token or key of the repository; the job stops if `.gitmodules` or `.lfsconfig` points elsewhere. If they are
used but switched off, **Check** says so. The content of submodules is not shown.

**Limits:** The view reads at most 5000 files and 6 MB of text; beyond that
it is marked as shortened and the form does not reject missing files. Jobs always clone the whole branch.

## Combined inventories

An inventory of the kind **Combined** joins several static and dynamic inventories of the same project, for example
`prod-linux` and a Proxmox source. Ansible reads all sources in one job; groups with the same name are merged.

| Field | Meaning |
|---|---|
| Sources | Static or dynamic inventories of this project; combined ones cannot be nested |
| Filter | Optional Ansible pattern, for example `webserver:&prod` or `all:!test`. Empty: all hosts |

The SSH host keys of all sources are used. The filter and the limit of the job are applied together; if they match
no host, the job stops before Ansible runs. Two dynamic sources of the same kind need the same credential.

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

## Settings in the browser

Administrators change SMTP, single sign-on (OIDC), LDAP/AD, job limits, backups and the allowed Git and webhook
targets under **Administration › Settings**, without a restart (other replicas follow within 5 seconds).

| Rule | Why |
|---|---|
| An environment variable on the server wins; the field is then locked | Values managed with Helm stay authoritative |
| Secrets (SMTP, OIDC, LDAP) are encrypted like credentials and never shown again | Leave empty to keep, tick **Remove** to delete |
| Saving is only possible up to 15 minutes after signing in with the second factor | An unattended browser is not enough |
| Every change is in the audit log, secrets as `***` | Traceability |
| Database, `DJANGO_SECRET_KEY`, `TACHYON_ENCRYPTION_KEYS`, hosts and origins, WebAuthn domain, executor, runner image and the 2FA requirement stay on the server | A wrong value here could lock everyone out or weaken the isolation of jobs |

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
2. The last 50 calls per webhook are kept with their result (started, ignored, denied), shown in the list.
3. Wrong secret: `401`, other branch or event: `200` and ignored, started: `202` with the job id. A job template
   with required survey questions cannot be started by a webhook (`409`).

## Teams

A team gives all its members one role in one or more projects (Administration › Teams). The highest role counts
when someone has access directly and through a team.

| Group source | Value in the field *Group in the identity provider* | Note |
|---|---|---|
| Microsoft Entra ID | Object ID of the group | Add the *groups* claim in the app registration (Token configuration › Add groups claim) |
| Keycloak | Group name with path, e.g. `/ansible-admins` | Client scope with the mapper *Group Membership*, claim name `groups` |
| LDAP / Active Directory | DN of the group | Direct membership (`memberOf`); nested groups are not resolved |

Members from the group are added and removed at each sign-in; members added by hand stay. The claim name can be
changed under Settings › Single sign-on (*Claim for groups*).

## Audit log

Administrators find the audit log under **Administration › Audit log**, owners of a project on the project page.
Filter by action (prefix such as `run.`), user, project and date, and export as CSV (opens in Excel) or JSON Lines
(one entry per line, for a SIEM). Every export is itself written to the audit log. Secrets are masked before they
are stored.

## Apply only after check mode

A job template can require a check mode run before apply (**Execution › Apply only after check mode**, hours).
Apply is then refused until a check mode run of this template has finished without failures, after the last change
to the template and within the given hours. The rule applies to every way of starting: by hand, API, schedule,
webhook, workflow and provisioning callback. In a workflow, put a check mode step before the apply step.

The check must have run with the same values as the apply: inventory, environment, limit, tags, variables and
options. Apply then runs on the commit that was checked; if the branch has moved on, or the template was changed
after apply was started, the job stops and asks for a new check.

## Windows hosts

1. In the inventory, set the connection for the Windows group, for example in `group_vars/windows.yml`:
   `ansible_connection: winrm`, `ansible_winrm_transport: ntlm`. Ansible uses HTTPS on port 5986. If
   `winrm enumerate winrm/config/listener` on the server only shows HTTP, set `ansible_port: 5985` or create an HTTPS
   listener. SSH host keys are not needed for WinRM.
2. **Credentials**: create one of the type **Windows (WinRM)** with user and password. It sets `ansible_user` and
   `ansible_password` for the job; the password is encrypted and masked in the output.
3. In the job template, choose the target system **Windows** and select the credential. The form then hides sudo.
4. Add `ansible.windows` to `collections/requirements.yml` in your repository. Test with `ansible.windows.win_ping`.

With `ansible_winrm_server_cert_validation: ignore` nobody checks which server answers. Use a certificate of your own CA
in production.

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

Placeholders are replaced by Tachyon itself; no Jinja is evaluated. Environment variables such as `PATH`, `LD_*`,
`PYTHON*` and `ANSIBLE_*` and the SSH host key variables are refused. Credentials of the type are created in the
project like any other credential and attached to a job template under **Other credentials**. Variables arrive as
unsafe values (Ansible does not evaluate them); survey answers with the same name win.

## Provisioning callback

A new host can fetch its configuration itself. On the job template page, **Provisioning callback › Enable** shows
a URL and a key once (only a hash is stored). The host calls:

```bash
curl -fsS -X POST -H "X-Tachyon-Key: <key>" https://tachyon.example.org/callback/<uuid>
```

Tachyon looks up the caller's IP address in the template's inventory (host name or `ansible_host`; static
inventories only) and starts the template with apply, limited to that host. Answers: `201` job started, `403` wrong
key, `400` IP not in the inventory, `409` a job for this host is still running or apply is locked, `429` more than
30 wrong keys from this IP within 15 minutes (the same limit applies to incoming webhooks). Behind a reverse
proxy, set `TACHYON_TRUSTED_PROXIES` so the real client address is used.

## Facts per host

With **Store facts** in a job template, the job pod collects the facts that `gather_facts`/`setup` return and
reports them to Tachyon after the playbook. The host page shows a summary (system, kernel, IPv4, CPUs, memory) and
all facts as JSON; the API returns them under `/api/v1/projects/{slug}/host-facts?name=…`. Only the last state per host
is kept. Facts are not fed back into later jobs; playbooks that need them keep `gather_facts: true`.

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
| `tachyon_info{version}` | gauge | running version |

Example alert: `increase(tachyon_jobs_finished_total{status="failed"}[1h]) > 3`.

## SSH host keys and YAML checks

Tachyon always checks host keys against the `known_hosts` of the inventory. Variables that would switch this off are
rejected when saving templates, environments and inventories, and when reading inventories from a repository:
`ansible_host_key_checking`, `ansible_ssh_host_key_checking`, `ansible_paramiko_host_key_checking`,
`ansible_ssh_executable`, and the `ansible_ssh_*_args`/`ansible_scp_extra_args`/`ansible_sftp_extra_args` variables
when they contain `StrictHostKeyChecking`, `UserKnownHostsFile`, `GlobalKnownHostsFile` or `KnownHostsCommand`.
Other SSH options, e.g. `-o ProxyJump=bastion`, stay allowed. Variables in `group_vars/` and `host_vars/` next to the playbook
are not checked; whoever can push to the repository is trusted.

**Scan host keys** (inventory page) asks every host for its keys, with the address and port from the inventory
including `group_vars` and `host_vars`. Tachyon keeps the strongest key per host (Ed25519, then ECDSA, then RSA).

1. Run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the server and compare the fingerprint.
2. Tick the hosts you compared and choose **Trust selected**. The fingerprint itself is not entered anywhere.

| State | Meaning | Ticked |
|---|---|---|
| New | No key stored for this host yet | yes |
| Known | Same key as stored. The box only appears if there are other entries for the host; they are then removed | yes |
| Changed | A different key, or a different key type, than stored. Reinstalled server or an attack | no |

### Different users or ports per host

Leave the user in the SSH credential empty (otherwise it applies to all hosts) and set it in the inventory, for example
in `inventories/linux/host_vars/lxc-04.yml`:

```yaml
ansible_port: 2222
ansible_user: alex
```

The public key must be in `~/.ssh/authorized_keys` of that user. 
**Different keys:** choose the main key in the job template and tick up to four under **More SSH keys**. SSH tries them in
turn; servers disconnect after too many attempts (`MaxAuthTries`, default 6). Only the user of the main credential counts.

YAML fields (extra variables, environment variables, survey, YAML inventories) are checked while typing with the
same rules as on saving. Errors show line and column; a click jumps to the line. Duplicate keys appear as a hint.

## Launch variables are data

Variables entered at launch (form or API) and survey answers are passed to Ansible as `!unsafe`: Jinja in them is
not evaluated, so `{{ lookup('pipe', …) }}` cannot run code in the job. Users with the runner role cannot set
variables starting with `ansible_` at launch; editors can. Password answers are masked in the output.

## Search and dark mode

The search field at the top (key `/`) finds projects, job templates, workflows, hosts, inventories, repositories and
environments by name, and jobs by number (`#123`), in all projects the person may see. Contents and secrets are
not searched. The moon/sun button switches between light and dark; without a choice Tachyon follows the system.

## Ad hoc commands

Maintainers and owners can run single modules under **Project › Ad hoc**. The allowed modules come from
`TACHYON_ADHOC_MODULES` (comma-separated). Default: `ping, setup, command, shell, service, systemd_service,
package, apt, dnf, user, group, reboot` and the Windows counterparts. To allow fewer modules, for example without
`shell` and `command`: `--set adhocModules="ping\,setup\,service\,systemd_service\,package\,apt\,dnf"`.

## High availability: more copies

| Part | How | What it protects against |
|---|---|---|
| Web | `--set web.replicas=2` (or 3). From 2 on, the chart adds a PodDisruptionBudget | A crashed pod, downtime during updates |
| Worker | `--set worker.replicas=2`; each copy runs up to `runs.maxParallel` jobs | A crashed worker, more parallel jobs |
| Schedules | `tachyon-beat`, always 1 copy; Kubernetes restarts it if it fails | Schedules never start twice |
| PostgreSQL | `postgres.external.enabled=true` with a cluster from the CloudNativePG operator (1 primary, 1–2 replicas, automatic failover) | Loss of the database pod or its node |
| Redis | 1 copy. Only the queue lives there; if it restarts, new jobs wait, nothing is lost | – |

**One node is still one point of failure.** If the server goes down, all copies go down with it. Real failover
needs **three k3s server nodes** with embedded etcd (`curl -sfL https://get.k3s.io | sh -s - server --cluster-init`
on the first node, then join the other two with its token). With several nodes:

- `--set web.spread=true` spreads the web copies across nodes.
- The backup volume must be **ReadWriteMany**, because every web copy mounts it (for example Longhorn:
  `--set postgres.backup.accessMode=ReadWriteMany --set postgres.backup.storageClass=longhorn`).
- External PostgreSQL with CloudNativePG: install the operator, create a `Cluster` named `tachyon-db` with the
  database `tachyon` and user `tachyon`, put its password into `DB_PASSWORD` of `tachyon-secrets`, then
  `--set postgres.external.enabled=true --set postgres.external.host=tachyon-db-rw.tachyon.svc`. The daily
  Tachyon backup keeps working against the external database.

Check the details of k3s HA and CloudNativePG in their documentation before production use; this section is the
Tachyon side only.

## Without Let's Encrypt (internal network only)

Use `--set tls.createIssuer=false --set tls.clusterIssuer=<your-issuer>`, for example a cert-manager issuer for
your internal CA. Without cert-manager: `--set tls.enabled=false` and terminate TLS in the reverse proxy in front.

**WebSocket:** the job page receives its live output over `wss://…/ws/`. Traefik in k3s forwards WebSockets
without extra settings. A reverse proxy in front of it (nginx, HAProxy, F5) must pass the `Upgrade` and
`Connection` headers for `/ws/`; otherwise the page falls back to polling once per second, which still works.

## Sources

- k3s quick start: https://docs.k3s.io/quick-start
- k3s requirements and firewall: https://docs.k3s.io/installation/requirements
- k3s configuration file: https://docs.k3s.io/installation/configuration
- k3s secrets encryption: https://docs.k3s.io/security/secrets-encryption
- Install Helm: https://helm.sh/docs/intro/install/
- cert-manager with Helm: https://cert-manager.io/docs/installation/helm/
- Proxmox inventory plugin: https://docs.ansible.com/ansible/latest/collections/community/proxmox/proxmox_inventory.html
- Galaxy server configuration (`ANSIBLE_GALAXY_SERVER_<ID>_<KEY>`): https://docs.ansible.com/ansible/latest/collections_guide/collections_installing.html#configuring-the-ansible-galaxy-client
- GitLab webhook events: https://docs.gitlab.com/user/project/integrations/webhook_events/
- Azure DevOps service hook events: https://learn.microsoft.com/azure/devops/service-hooks/events
- Azure inventory plugin: https://docs.ansible.com/ansible/latest/collections/azure/azcollection/azure_rm_inventory.html
