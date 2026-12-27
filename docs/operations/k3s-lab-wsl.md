# Learning lab: Tachyon on k3s in WSL

Set up Tachyon on your own computer the way it runs on a server later: k3s, Helm and a separate pod for every job. Each step
says what is created and how to look at it.

> Only for learning and testing. For a team, use the [installation on Debian 13](installation-k3s-debian13.md).

You need Windows 11 with WSL 2 and Debian or Ubuntu, about 8 GB of free memory and 20 GB of disk space.

## The big picture

```mermaid
flowchart LR
  B[Browser in Windows] --> T[Traefik<br>Ingress]
  subgraph tachyon [Namespace tachyon]
    W[tachyon-web<br>interface, API, WebSocket]
    K[tachyon-worker<br>starts job pods]
    T2[tachyon-tasks<br>schedules, notifications]
    S[tachyon-beat<br>clock]
    P[(tachyon-postgres)]
    R[(tachyon-redis<br>queue)]
    C[CronJob tachyon-backup]
  end
  subgraph runs [Namespace tachyon-runs]
    J[One pod per job]
  end
  T --> W
  W --> P & R
  S --> R
  R --> K & T2
  K --> J
  C --> P
```

A NetworkPolicy keeps the job pods away from the database, Redis and the Kubernetes API.

| Word | Meaning |
|---|---|
| **Pod** | One or more running containers with their own IP address |
| **Deployment** | Keeps a certain number of pods running and replaces crashed ones |
| **Service** | A fixed name and address for pods, for example `tachyon-postgres` |
| **Ingress** | Rule that leads an address from outside to a service, here through Traefik |
| **Namespace** | Separate area with its own rules |
| **NetworkPolicy** | Firewall between pods |
| **Secret / ConfigMap** | Secret and normal settings that pods receive as environment variables |
| **Helm chart** | Template that creates all these objects from one `values.yaml` |

## 1. Turn on systemd in WSL

k3s runs as a systemd service. Check first, new installations often have it already:

```bash
systemctl is-system-running        # "running" or "degraded" are both fine: continue with step 2
```

Otherwise add these lines to `/etc/wsl.conf` (`sudo nano /etc/wsl.conf`), run `wsl --shutdown` in PowerShell and open WSL again:

```ini
[boot]
systemd=true
```

## 2. Docker, to build the images

```bash
sudo apt-get update
sudo apt-get install -y docker.io git curl
sudo usermod -aG docker "$USER"   # then open WSL again, so that the group applies
```

Docker Desktop with WSL integration works as well.

## 3. Install k3s

Download the install script, read it, then run it:

```bash
curl -sfL https://get.k3s.io -o install-k3s.sh
less install-k3s.sh
sudo sh install-k3s.sh
```

Give your own user access, so that `kubectl` and `helm` work without `sudo`:

```bash
mkdir -p ~/.kube
sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config && sudo chown "$USER" ~/.kube/config && chmod 600 ~/.kube/config
echo 'export KUBECONFIG=~/.kube/config' >> ~/.bashrc && . ~/.bashrc
kubectl get nodes                 # one node, status Ready
```

`kubectl get pods -A` shows the parts of k3s itself: `coredns` (names in the cluster), `traefik` (Ingress),
`local-path-provisioner` (volumes as folders on the disk) and `metrics-server`.

## 4. Install Helm

Follow "From Apt (Debian/Ubuntu)" on <https://helm.sh/docs/intro/install/>, then check with `helm version`.

## 5. Build the images and load them into k3s

In the Tachyon folder inside WSL, not below `/mnt/c`:

```bash
cd ~/tachyon
docker build -f deploy/Dockerfile        -t tachyon:dev .
docker build -f deploy/Dockerfile.runner -t tachyon-runner:dev .
docker save tachyon:dev tachyon-runner:dev | sudo k3s ctr images import -
sudo k3s ctr images ls | grep tachyon
```

k3s uses containerd, not Docker, and does not see Docker's images. The import copies them over without a registry.

## 6. Create the secrets

```bash
kubectl create namespace tachyon
kubectl -n tachyon create secret generic tachyon-secrets \
  --from-literal=DJANGO_SECRET_KEY="$(openssl rand -base64 64 | tr -d '\n')" \
  --from-literal=DB_PASSWORD="$(openssl rand -base64 32 | tr -d '\n=/+')" \
  --from-literal=TACHYON_ENCRYPTION_KEYS="k1:$(openssl rand -base64 32 | tr -d '\n')"
```

A Kubernetes secret is only encoded with base64. Whoever may read secrets in the namespace sees the values.

## 7. Install Tachyon

```bash
helm install tachyon deploy/helm/tachyon -n tachyon \
  --set host=tachyon.localhost \
  --set tls.createIssuer=false \
  --set image.repository=tachyon --set image.tag=dev \
  --set runnerImage.repository=tachyon-runner --set runnerImage.tag=dev
kubectl -n tachyon get pods -w      # wait until web, worker, tasks, beat, postgres and redis are "Running", then Ctrl+C
```

There is no Let's Encrypt in the lab. Traefik answers with its own self-signed certificate, so the browser warns you once.

Look at what was created:

```bash
kubectl -n tachyon get deploy,svc,ingress,cronjob,pvc
kubectl get namespace tachyon-runs --show-labels          # pod-security.kubernetes.io/enforce=restricted
kubectl get networkpolicy -A
kubectl -n tachyon get configmap tachyon-config -o yaml   # all normal settings
```

A migration job sets up the database after every installation and update.

## 8. First sign-in

```bash
kubectl -n tachyon exec -it deploy/tachyon-web -- python manage.py createsuperuser
```

Open **https://tachyon.localhost** in Windows. At the first sign-in you register the second factor.

## 9. Watch a job

Take **Hello** from the [examples](../../examples/README.md), it needs no server. Start it in check mode, and meanwhile, in two WSL
windows:

```bash
kubectl -n tachyon-runs get pods -w               # a pod appears, runs and disappears
kubectl -n tachyon logs deploy/tachyon-worker -f
```

The steps in between are drawn in the [architecture](../architecture.md#one-job-step-by-step). To test that a job pod cannot
reach the database, use the command under
[Verify the isolation](installation-k3s-debian13.md#9-verify-the-isolation), here without `sudo k3s`.

## 10. When something does not work

| Question | Command |
|---|---|
| Which pods are not running? | `kubectl -n tachyon get pods` |
| Why does a pod not start? | `kubectl -n tachyon describe pod <name>`, events are at the end |
| What does the application say? | `kubectl -n tachyon logs deploy/tachyon-web` |
| Has the migration finished? | `kubectl -n tachyon get jobs` |
| Does the request arrive? | `kubectl -n kube-system logs deploy/traefik` |
| Is a job pod stuck? | `kubectl -n tachyon-runs get pods`, then `describe` |

- `ErrImageNeverPull` or `ImagePullBackOff`: the images are not imported, or the tag is wrong.
- `CrashLoopBackOff` of the web pod: the secret is missing or has the wrong name.

## 11. Update

```bash
docker build -f deploy/Dockerfile -t tachyon:dev2 . && docker save tachyon:dev2 | sudo k3s ctr images import -
helm upgrade tachyon deploy/helm/tachyon -n tachyon --reset-then-reuse-values --set image.tag=dev2
kubectl -n tachyon rollout status deploy/tachyon-web
```

`helm history tachyon -n tachyon` lists the versions, `helm rollback tachyon 1 -n tachyon` goes back to the first one. It does
not undo database migrations.

## 12. Try several copies

```bash
helm upgrade tachyon deploy/helm/tachyon -n tachyon --reset-then-reuse-values --set web.replicas=2 --set worker.replicas=2
kubectl -n tachyon get pods
kubectl -n tachyon delete "$(kubectl -n tachyon get pod -l app.kubernetes.io/name=tachyon-web -o name | head -1)"
```

The page stays available while Kubernetes starts a new pod. This protects against a crashed pod, not against the loss of the
computer: see [High availability](installation-k3s-debian13.md#high-availability-more-copies).

## 13. Clean up

```bash
helm uninstall tachyon -n tachyon
kubectl delete namespace tachyon tachyon-runs      # also deletes the database and the backups
/usr/local/bin/k3s-uninstall.sh                    # removes k3s completely
```
