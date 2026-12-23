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

## 9. Verify the isolation

A test pod in the jobs namespace must not reach the database. An error (timeout) is expected:

```bash
sudo k3s kubectl -n tachyon-runs run nettest --rm -it --restart=Never \
  --image=busybox:1.37 --overrides='{"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"nettest","image":"busybox:1.37","command":["nc","-zv","-w","5","tachyon-postgres.tachyon.svc.cluster.local","5432"],"securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}'
```

## 10. Updates

Create a backup first (**Administration › Backups**), then:

```bash
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values \
  --set image.tag=<version> --set runnerImage.tag=<version>
```

The database is migrated automatically. To update k3s, run its install script again.

## 11. Backups

Every night Tachyon creates an encrypted backup of the database and keeps the latest 10. Time and number are under
**Administration › Backups**. Copy the backups to another place regularly, and keep `TACHYON_ENCRYPTION_KEYS` separately.

**Restore on a new server:** install Tachyon with the same `TACHYON_ENCRYPTION_KEYS`, then:

```bash
WEB=$(sudo k3s kubectl -n tachyon get pod -l app.kubernetes.io/name=tachyon-web -o jsonpath='{.items[0].metadata.name}')
sudo k3s kubectl -n tachyon cp <file>.tbk "$WEB":/var/lib/tachyon/backups/
sudo k3s kubectl -n tachyon exec -it "$WEB" -- python manage.py tachyon_restore <file>.tbk
sudo k3s kubectl -n tachyon rollout restart deploy/tachyon-web deploy/tachyon-worker deploy/tachyon-beat
```

The restore replaces all data. Try it once on a test server before you need it.

## 12. Next steps

Single sign-on, e-mail, webhooks, secret stores and monitoring are described in [Configuration](configuration.md), the work
with Tachyon in the [user guide](../guide/README.md).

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

- k3s: [quick start](https://docs.k3s.io/quick-start), [requirements](https://docs.k3s.io/installation/requirements),
  [configuration file](https://docs.k3s.io/installation/configuration),
  [secrets encryption](https://docs.k3s.io/security/secrets-encryption)
- [Install Helm](https://helm.sh/docs/intro/install/)
- [cert-manager with Helm](https://cert-manager.io/docs/installation/helm/)
