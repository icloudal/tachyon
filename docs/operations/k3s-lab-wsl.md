# Lernumgebung: Tachyon auf k3s in der WSL

Diese Anleitung baut Tachyon auf deinem eigenen PC so auf, wie es später auf dem Server läuft: k3s, Helm,
eigene Pods für jeden Job. Ziel ist, **zu verstehen, was passiert**. Darum steht bei jedem Schritt, was entsteht
und wie du es dir ansiehst.

> Nur zum Lernen und Testen. Die WSL ist kein Server für das Team. Für den Betrieb gilt
> [installation-k3s-debian13.md](installation-k3s-debian13.md).

Voraussetzungen: Windows 11 mit WSL 2 und Debian oder Ubuntu, etwa 8 GB freier Arbeitsspeicher, 20 GB Platz.

## Das Bild im Kopf

```
Windows-Browser ──► https://tachyon.localhost
                       │
                 ┌─────▼──────────────── k3s (ein Knoten = deine WSL) ────────────────────────┐
                 │  Traefik (Ingress)   leitet die Anfrage an den Web-Pod weiter               │
                 │                                                                            │
                 │  Namespace tachyon                                                         │
                 │   ├─ tachyon-web       Oberfläche, API, WebSocket                          │
                 │   ├─ tachyon-worker    holt Jobs aus der Warteschlange, startet Job-Pods    │
                 │   ├─ tachyon-beat      prüft jede Minute die Zeitpläne (immer 1 Kopie)       │
                 │   ├─ tachyon-postgres  Datenbank (Volume)                                   │
                 │   ├─ tachyon-redis     Warteschlange                                        │
                 │   └─ CronJob tachyon-backup  tägliche verschlüsselte Sicherung              │
                 │                                                                            │
                 │  Namespace tachyon-runs                                                    │
                 │   └─ ein Pod pro Job: ansible-playbook, danach gelöscht.                    │
                 │      NetworkPolicy: kein Zugriff auf Datenbank, Redis oder Kubernetes-API   │
                 └────────────────────────────────────────────────────────────────────────────┘
```

Begriffe in einem Satz:

| Begriff | Bedeutung |
|---|---|
| **Pod** | Ein laufender Container (oder mehrere) mit eigener IP |
| **Deployment** | Sorgt dafür, dass eine bestimmte Anzahl Pods läuft, ersetzt abgestürzte |
| **Service** | Fester Name und Adresse für Pods, z. B. `tachyon-postgres` |
| **Ingress** | Regel, welche Adresse von aussen zu welchem Service geht (hier über Traefik) |
| **Namespace** | Abgetrennter Bereich mit eigenen Regeln |
| **NetworkPolicy** | Firewall zwischen Pods |
| **Secret / ConfigMap** | Geheime bzw. normale Einstellungen, die Pods als Umgebungsvariablen bekommen |
| **Helm-Chart** | Vorlage, die alle diese Objekte aus einer `values.yaml` erzeugt |

## 1. systemd in der WSL einschalten

k3s läuft als systemd-Dienst. In der WSL:

```bash
sudo tee /etc/wsl.conf >/dev/null <<'EOF'
[boot]
systemd=true
EOF
```

In Windows (PowerShell): `wsl --shutdown`, dann die WSL neu öffnen. Prüfen: `systemctl is-system-running`
zeigt `running` oder `degraded` (beides ist in Ordnung).

## 2. Docker zum Bauen der Images

k3s braucht nur fertige Images. Gebaut werden sie mit Docker:

```bash
sudo apt-get update
sudo apt-get install -y docker.io git curl
sudo usermod -aG docker "$USER"   # danach WSL neu öffnen, damit die Gruppe gilt
```

Mit Docker Desktop und eingeschalteter WSL-Integration ist das schon erledigt.

## 3. k3s installieren

```bash
curl -sfL https://get.k3s.io | sh -
mkdir -p ~/.kube && sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config && sudo chown "$USER" ~/.kube/config
kubectl get nodes                                # ein Knoten, Status Ready
```

**Was ist entstanden?** `kubectl get pods -A` zeigt die Bausteine von k3s selbst: `coredns` (Namen im Cluster),
`traefik` (Ingress), `local-path-provisioner` (Volumes als Ordner auf der Festplatte), `metrics-server`.
Das Installationsskript legt `kubectl` gleich mit an; dank der kopierten Config läuft es ohne sudo.

## 4. Helm installieren

```bash
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-4 | bash
helm version
```

## 5. Images bauen und in k3s laden

Im Tachyon-Ordner (in der WSL, nicht unter `/mnt/c`):

```bash
cd ~/tachyon
docker build -f deploy/Dockerfile        -t tachyon:dev .
docker build -f deploy/Dockerfile.runner -t tachyon-runner:dev .
docker save tachyon:dev tachyon-runner:dev | sudo k3s ctr images import -
sudo k3s ctr images ls | grep tachyon
```

**Warum `ctr images import`?** k3s nutzt nicht Docker, sondern containerd. Images aus Docker sind dort nicht
automatisch sichtbar. Der Import legt sie direkt in den Speicher von k3s, ohne Registry. Auf dem Server nimmst du
stattdessen die Images aus ghcr.io oder eurer Registry.

## 6. Secrets anlegen

Die Geheimnisse legst du selbst an, das Chart erzeugt sie bewusst nicht:

```bash
kubectl create namespace tachyon
kubectl -n tachyon create secret generic tachyon-secrets \
  --from-literal=DJANGO_SECRET_KEY="$(openssl rand -base64 64 | tr -d '\n')" \
  --from-literal=DB_PASSWORD="$(openssl rand -base64 32 | tr -d '\n=/+')" \
  --from-literal=TACHYON_ENCRYPTION_KEYS="k1:$(openssl rand -base64 32 | tr -d '\n')"
kubectl -n tachyon get secret tachyon-secrets -o jsonpath='{.data}' | head -c 120; echo   # base64, nicht verschlüsselt!
```

Merke: Ein Kubernetes-Secret ist nur base64-kodiert. Wer im Namespace Secrets lesen darf, sieht die Werte.

## 7. Tachyon installieren

```bash
helm install tachyon deploy/helm/tachyon -n tachyon \
  --set host=tachyon.localhost \
  --set tls.createIssuer=false \
  --set image.repository=tachyon --set image.tag=dev \
  --set runnerImage.repository=tachyon-runner --set runnerImage.tag=dev
kubectl -n tachyon get pods -w      # warten, bis web, worker, beat, postgres und redis «Running» sind (Strg+C)
```

`tls.createIssuer=false`: In der Lernumgebung gibt es kein Let's Encrypt. Traefik antwortet dann mit seinem
eigenen, selbst signierten Zertifikat. Der Browser warnt einmal, das ist hier erwartet.

**Was ist entstanden?**

```bash
kubectl -n tachyon get deploy,svc,ingress,cronjob,pvc
kubectl get namespace tachyon-runs --show-labels   # pod-security.kubernetes.io/enforce=restricted
kubectl get networkpolicy -A                       # runs-isolation, tachyon-postgres, tachyon-redis, tachyon-web
kubectl -n tachyon get configmap tachyon-config -o yaml   # alle normalen Einstellungen
```

- Der **Migrations-Job** (`tachyon-migrate-1`) lief einmal nach der Installation und hat die Datenbank angelegt.
  Helm startet ihn bei jedem Update wieder.
- Die **PVCs** sind die Festplatten für Postgres und Backups (local-path: Ordner unter `/var/lib/rancher/k3s/storage`).

## 8. Erster Login

```bash
kubectl -n tachyon exec -it deploy/tachyon-web -- python manage.py createsuperuser
```

Im Windows-Browser: **https://tachyon.localhost** (Adressen auf `.localhost` zeigen immer auf den eigenen
Rechner, WSL 2 leitet `localhost` weiter). Beim ersten Login richtest du den zweiten Faktor ein.

## 9. Einen Job beobachten

Lege ein Projekt, ein Repository, ein Inventory und ein Job-Template an und starte einen Check-Mode-Job. Dabei
in der WSL:

```bash
kubectl -n tachyon-runs get pods -w          # ein Pod erscheint, läuft und verschwindet wieder
kubectl -n tachyon logs deploy/tachyon-worker -f
```

**Was passiert?** Der Web-Pod schreibt den Job in die Datenbank und in die Warteschlange (Redis). Der Worker holt
ihn, baut die Job-Beschreibung mit den entschlüsselten Zugangsdaten und startet im Namespace `tachyon-runs` einen
Pod mit dem Runner-Image. Die Ausgabe fliesst zurück in die Datenbank, die Seite zeigt sie per WebSocket live.
Danach wird der Pod gelöscht, die Zugangsdaten verschwinden mit ihm.

Die Isolation selbst prüfen (Erwartung: Timeout, der Job-Namespace erreicht die Datenbank nicht):

```bash
kubectl -n tachyon-runs run nettest --rm -it --restart=Never --image=busybox:1.37 \
  --overrides='{"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"nettest","image":"busybox:1.37","command":["nc","-zv","-w","5","tachyon-postgres.tachyon.svc.cluster.local","5432"],"securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}'
```

## 10. Nachschauen, wenn etwas nicht geht

| Frage | Befehl |
|---|---|
| Welche Pods laufen nicht? | `kubectl -n tachyon get pods` |
| Warum startet ein Pod nicht? | `kubectl -n tachyon describe pod <name>` (unten stehen die Events) |
| Was sagt die Anwendung? | `kubectl -n tachyon logs deploy/tachyon-web` |
| Ist die Migration durchgelaufen? | `kubectl -n tachyon get jobs` |
| Kommt der Ingress an? | `kubectl -n kube-system logs deploy/traefik` |
| Hängt ein Job-Pod? | `kubectl -n tachyon-runs get pods`, dann `describe` |

Häufige Ursachen: `ErrImageNeverPull` oder `ImagePullBackOff` (Images nicht importiert oder falscher Tag),
`CrashLoopBackOff` beim Web-Pod (Secret fehlt oder ist falsch benannt).

## 11. Ändern und aktualisieren

Neues Image bauen, importieren, dann Helm anstossen:

```bash
docker build -f deploy/Dockerfile -t tachyon:dev2 . && docker save tachyon:dev2 | sudo k3s ctr images import -
helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values --set image.tag=dev2
kubectl -n tachyon rollout status deploy/tachyon-web
```

Helm vergleicht die neue Vorlage mit dem Stand im Cluster und ändert nur, was nötig ist. `helm history tachyon -n
tachyon` zeigt die Versionen, `helm rollback tachyon 1 -n tachyon` geht zurück.

## 12. Aufräumen

```bash
helm uninstall tachyon -n tachyon
kubectl delete namespace tachyon tachyon-runs      # löscht auch Datenbank-Volume und Backups
/usr/local/bin/k3s-uninstall.sh                     # k3s komplett entfernen
```

## Nächster Schritt: mehrere Kopien

Probier es direkt aus:

```bash
helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values --set web.replicas=2 --set worker.replicas=2
kubectl -n tachyon get pods -o wide        # zwei Web- und zwei Worker-Pods
kubectl -n tachyon get pdb                 # PodDisruptionBudget: mindestens 1 Web-Pod bleibt
kubectl -n tachyon delete "$(kubectl -n tachyon get pod -l app.kubernetes.io/name=tachyon-web -o name | head -1)"
                                           # ein Web-Pod weg: die Seite bleibt erreichbar, Kubernetes startet ihn neu
```

Auf einem einzigen Knoten schützt das vor abgestürzten Pods und Ausfällen beim Update, nicht vor dem Ausfall des
Rechners. Dafür braucht es drei k3s-Knoten und eine hochverfügbare Datenbank, siehe «High availability» in
[installation-k3s-debian13.md](installation-k3s-debian13.md).
