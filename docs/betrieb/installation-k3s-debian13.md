# Tachyon auf k3s installieren (Debian 13 «trixie»)

Diese Anleitung bringt Tachyon auf einen einzelnen Debian-13-Server mit k3s. Alle Befehle stammen aus den
offiziellen Anleitungen von k3s, Helm und cert-manager (Links am Ende). Befehle mit `sudo` ändern das System,
alle anderen lesen nur.

Zeitbedarf: etwa eine Stunde. Voraussetzungen:

- Debian 13 mit sudo-Rechten, mindestens 2 CPU und 2 GB RAM (k3s), für Tachyon empfohlen 4 CPU und 8 GB
- Ein DNS-Name für Tachyon (z. B. `tachyon.firma.ch`), der auf die IP des Servers zeigt
- Für ein Zertifikat von Let's Encrypt müssen Port 80 und 443 aus dem Internet erreichbar sein.
  Nur intern erreichbar? Dann siehe Abschnitt «Ohne Let's Encrypt»
- Eine Container-Registry (z. B. die GitLab Container Registry) oder der Import der Images direkt auf dem Server

## 1. System aktualisieren

```bash
sudo apt-get update && sudo apt-get -y full-upgrade
sudo apt-get install -y curl gpg ufw
```

## 2. Firewall (ufw)

k3s braucht bei aktivem ufw Regeln für das Pod- und das Service-Netz. Den Kubernetes-Port 6443 nur aus dem
Admin-Netz erlauben, nie aus dem Internet. `192.0.2.0/24` durch euer Admin-Netz ersetzen:

```bash
sudo ufw default deny incoming
sudo ufw allow from 192.0.2.0/24 to any port 22 proto tcp     # SSH nur aus dem Admin-Netz
sudo ufw allow 80/tcp                                         # HTTP (Let's Encrypt, Weiterleitung)
sudo ufw allow 443/tcp                                        # HTTPS
sudo ufw allow from 192.0.2.0/24 to any port 6443 proto tcp   # Kubernetes-API nur intern
sudo ufw allow from 10.42.0.0/16 to any                       # Pods
sudo ufw allow from 10.43.0.0/16 to any                       # Services
sudo ufw enable
```

## 3. k3s installieren

Verschlüsselung der Kubernetes-Secrets einschalten, bevor k3s zum ersten Mal startet (später geht es nur mit
Neustart). Jede Kommandozeilen-Option von k3s entspricht einem Schlüssel in `/etc/rancher/k3s/config.yaml`:

```bash
sudo mkdir -p /etc/rancher/k3s
printf 'secrets-encryption: true\n' | sudo tee /etc/rancher/k3s/config.yaml
```

Installationsskript herunterladen, lesen, dann ausführen (statt es ungeprüft per Pipe zu starten):

```bash
curl -sfL https://get.k3s.io -o install-k3s.sh
less install-k3s.sh
sudo sh install-k3s.sh
```

Prüfen:

```bash
sudo k3s kubectl get nodes          # Status «Ready»
sudo k3s secrets-encrypt status     # Encryption Status: Enabled
```

Die Zugangsdatei für kubectl liegt unter `/etc/rancher/k3s/k3s.yaml` und ist nur für root lesbar. So lassen:
alle `kubectl`- und `helm`-Befehle unten laufen mit `sudo`, Helm bekommt die Datei über `KUBECONFIG`.

## 4. Helm installieren

Helm aus dem offiziellen Debian-Paketarchiv installieren. Die genauen Befehle inklusive Prüfung des
Fingerabdrucks des Signaturschlüssels (`DDF78C3E6EBB2D2CC223C95C62BA89D07698DBC6`) stehen auf
https://helm.sh/docs/intro/install/ unter «From Apt (Debian/Ubuntu)». Danach:

```bash
helm version
```

## 5. cert-manager (Zertifikate von Let's Encrypt)

```bash
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm install cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --version v1.22.0 --namespace cert-manager --create-namespace --set crds.enabled=true
sudo k3s kubectl -n cert-manager get pods      # alle «Running»
```

## 6. Images bauen

Auf einem Rechner mit Docker im Tachyon-Ordner (Registry-Adresse anpassen):

```bash
docker build -f deploy/Dockerfile        -t registry.firma.ch/infra/tachyon:0.1.0 .
docker build -f deploy/Dockerfile.runner -t registry.firma.ch/infra/tachyon-runner:0.1.0 .
docker push registry.firma.ch/infra/tachyon:0.1.0
docker push registry.firma.ch/infra/tachyon-runner:0.1.0
```

Ohne Registry: Images als Datei speichern (`docker save … -o tachyon.tar`), auf den Server kopieren und mit
`sudo k3s ctr images import tachyon.tar` einspielen. Dann `image.pullPolicy=Never` setzen.

## 7. Geheimnisse anlegen

Die Geheimnisse legt ihr selbst an, das Helm-Chart erzeugt sie bewusst nicht. Werte werden zufällig erzeugt und
nirgends angezeigt:

```bash
sudo k3s kubectl create namespace tachyon
sudo k3s kubectl -n tachyon create secret generic tachyon-secrets \
  --from-literal=DJANGO_SECRET_KEY="$(openssl rand -base64 64 | tr -d '\n')" \
  --from-literal=DB_PASSWORD="$(openssl rand -base64 32 | tr -d '\n=/+')" \
  --from-literal=TACHYON_ENCRYPTION_KEYS="k1:$(openssl rand -base64 32 | tr -d '\n')"
```

**Wichtig:** `TACHYON_ENCRYPTION_KEYS` sofort zusätzlich sicher aufbewahren (z. B. im Passwort-Tresor des Teams).
Ohne diesen Schlüssel lassen sich die gespeicherten Zugangsdaten auch aus einem Backup nicht wiederherstellen:

```bash
sudo k3s kubectl -n tachyon get secret tachyon-secrets -o jsonpath='{.data.TACHYON_ENCRYPTION_KEYS}' | base64 -d; echo
```

## 8. Tachyon installieren

```bash
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm install tachyon deploy/helm/tachyon -n tachyon \
  --set host=tachyon.firma.ch \
  --set tls.email=admin@firma.ch \
  --set image.repository=registry.firma.ch/infra/tachyon \
  --set runnerImage.repository=registry.firma.ch/infra/tachyon-runner \
  --set gitAllowedHosts="gitlab.firma.ch\,dev.azure.com"
sudo k3s kubectl -n tachyon get pods     # web, worker, postgres, redis «Running»
```

Ersten Admin anlegen:

```bash
sudo k3s kubectl -n tachyon exec -it deploy/tachyon-web -- python manage.py createsuperuser
```

Dann https://tachyon.firma.ch öffnen.

## 9. Isolierung prüfen

Ein Test-Pod im Lauf-Namespace darf die Datenbank nicht erreichen. Erwartet wird ein Fehler (Zeitüberschreitung):

```bash
sudo k3s kubectl -n tachyon-runs run netztest --rm -it --restart=Never \
  --image=busybox:1.37 --overrides='{"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"netztest","image":"busybox:1.37","command":["nc","-zv","-w","5","tachyon-postgres.tachyon.svc.cluster.local","5432"],"securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}'
```

## 10. Updates und Backups

- Update: neue Images bauen, dann `helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values --set image.tag=… --set runnerImage.tag=…`
  (die Datenbank-Migration läuft automatisch)
- k3s aktualisieren: Installationsskript erneut ausführen, vorher Backup
- Backups: ein CronJob legt täglich um 02:17 ein verschlüsseltes Datenbank-Backup (AES-256-GCM) im Volume
  `tachyon-backups` an und behält die letzten 10 (`postgres.backup.schedule`, `postgres.backup.keep`; die Anzahl
  lässt sich auch unter **Administration › Einstellungen** ändern). Anzeigen, herunterladen, anlegen und
  wiederherstellen unter **Administration › Backups**. Zum Wiederherstellen braucht es dieselben
  `TACHYON_ENCRYPTION_KEYS`
- Backups zusätzlich regelmässig vom Server wegkopieren

## Ohne Let's Encrypt (nur internes Netz)

`--set tls.createIssuer=false --set tls.clusterIssuer=<euer-issuer>` verwenden, z. B. einen cert-manager-Issuer
für eure interne CA. Ohne cert-manager: `--set tls.enabled=false` und das Zertifikat im vorgelagerten Proxy
terminieren.

## Quellen

- k3s Quick-Start: https://docs.k3s.io/quick-start
- k3s Anforderungen und Firewall: https://docs.k3s.io/installation/requirements
- k3s Konfigurationsdatei: https://docs.k3s.io/installation/configuration
- k3s Verschlüsselung der Secrets: https://docs.k3s.io/security/secrets-encryption
- Helm installieren: https://helm.sh/docs/intro/install/
- cert-manager mit Helm: https://cert-manager.io/docs/installation/helm/
