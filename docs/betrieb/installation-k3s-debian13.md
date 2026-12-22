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
- Backups: ein CronJob legt einmal täglich zur Uhrzeit unter **Administration › Backups › Automatisches Backup** (Standard 02:17; der CronJob prüft alle 15 Minuten) ein verschlüsseltes Datenbank-Backup (AES-256-GCM) im Volume
  `tachyon-backups` an und behält die letzten 10 (`postgres.backup.schedule`, `postgres.backup.keep`; die Anzahl
  lässt sich auch unter **Administration › Einstellungen** ändern). Anzeigen, herunterladen, anlegen und
  wiederherstellen unter **Administration › Backups**. Zum Wiederherstellen braucht es dieselben
  `TACHYON_ENCRYPTION_KEYS`
- Backups zusätzlich regelmässig vom Server wegkopieren
- **Auf einem neuen Server wiederherstellen:** Tachyon mit denselben `TACHYON_ENCRYPTION_KEYS` installieren, die Datei ins
  Backup-Volume kopieren und einspielen. Es braucht dafür keinen Benutzer, die Datenbank darf leer sein:

  ```bash
  WEB=$(sudo k3s kubectl -n tachyon get pod -l app.kubernetes.io/name=tachyon-web -o jsonpath='{.items[0].metadata.name}')
  sudo k3s kubectl -n tachyon cp tachyon-20261222-021700.tbk "$WEB":/var/lib/tachyon/backups/
  sudo k3s kubectl -n tachyon exec -it "$WEB" -- python manage.py tachyon_restore tachyon-20261222-021700.tbk
  sudo k3s kubectl -n tachyon rollout restart deploy/tachyon-web deploy/tachyon-worker deploy/tachyon-beat
  ```

  Alles läuft in einer Transaktion, danach folgen die Migrationen; ein Backup einer älteren Version geht also auch. Ist die
  Datenbank nicht leer, wird vorher ein Sicherheits-Backup erstellt.
- **Dashboards:** **+** neben den Tabs legt ein eigenes Dashboard aus einer Vorlage an (höchstens 20 pro Person mit je 24 Widgets), jedes ist ein Tab. Gezeigt werden nur Daten aus Projekten, die die Person gerade sehen darf,
  auch wenn das Dashboard mit einem Projekt oder Team geteilt ist. Der Play-Knopf startet
  eine Diashow im Fenster, sie wartet, solange die Maus über dem Dashboard steht. Für einen Wandbildschirm die Adresse mit `?tv=1` öffnen,
  oder mit `?tv=slides` als Diashow durch alle (Dauer pro Dashboard unter **In der Diashow**, oder für alle gleich mit `&sek=20`); eine Sitzung endet nach 8 Stunden, danach ist eine neue Anmeldung nötig.
- **Dashboards weitergeben:** Der Download-Knopf speichert Aufbau und Einstellungen als JSON (keine Messwerte, aber den Text
  von Notizen). Laden unter **+ › Aus Datei laden**. Projekte werden über ihr Kürzel zugeordnet.
- **Alarme:** **Projekt › Benachrichtigungen** überwacht einen Messwert, zum Beispiel die Erfolgsquote. Der Beat-Prozess
  prüft alle fünf Minuten und meldet nur, wenn ein Alarm auslöst oder sich erledigt.
- **Aufbewahrung:** **Administration › Einstellungen › Jobs** löscht Job-Output und ganze Jobs nach einer Anzahl Tagen, jede
  Nacht um 03:37. Standard: nie. Der letzte Check-Mode- und Apply-Job jedes Templates und das Prüfprotokoll bleiben immer.
- **Sperrzeiten und Wartungsfenster:** Unter **Zeitpläne** legen Owner fest, wann Apply gesperrt oder nur erlaubt ist,
  wöchentlich oder einmalig, für alle oder einzelne Inventories. Gilt für jeden Startweg, auch API, Workflow und Webhook. Ein
  geplanter Apply-Job in einer Sperrzeit fällt aus und wird nicht nachgeholt; ein laufender Job wird nicht gestoppt. Im
  Notfall schaltet ein Owner das Fenster aus, das steht dann im Prüfprotokoll.
- **Verlorene Jobs:** Ein laufender Job meldet sich alle 15 Sekunden. Stürzt ein Worker ab, endet der Job nach rund drei
  Minuten als Fehler und sein Pod wird gelöscht. Einträge, die aus der Warteschlange verschwunden sind, werden neu eingereiht.

## SSH-Host-Keys

Tachyon verbindet nur mit Hosts, deren Key in `known_hosts` des Inventories steht. **Inventories › Name › Host-Keys scannen**
fragt alle Hosts ab, mit Adresse und Port aus dem Inventory samt `group_vars` und `host_vars`, und behält pro Host den
stärksten Key (Ed25519, ECDSA, RSA).

1. Auf dem Server `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` ausführen und den Fingerprint vergleichen.
2. Verglichene Hosts anhaken, **Ausgewählte übernehmen**. Der Fingerprint wird nirgends eingetragen.

| Zustand | Bedeutung | Angehakt |
|---|---|---|
| Neu | Für diesen Host ist noch kein Key hinterlegt | ja |
| Bekannt | Gleicher Key. Ein Häkchen erscheint nur, wenn es weitere Einträge gibt; sie werden dann entfernt | ja |
| Geändert | Anderer Key oder anderer Schlüsseltyp: Server neu installiert oder ein Angriff | nein |

## Verschiedene Benutzer, Ports und Schlüssel

- **Benutzer und Port pro Host:** im SSH-Credential den Benutzer leer lassen (sonst gilt er für alle Hosts) und
  `ansible_user` und `ansible_port` im Inventory oder in `host_vars/<host>.yml` setzen.
- **Verschiedene Schlüssel:** im Job-Template den Haupt-Schlüssel wählen und bis zu vier unter **Weitere SSH-Keys** anhaken.
  SSH probiert sie der Reihe nach. Es zählt nur der Benutzer des Haupt-Credentials.
- **Passwörter pro Host:** `ansible_password` oder `ansible_become_password` in `host_vars`, verschlüsselt mit Ansible Vault,
  dazu das Vault-Passwort als Credential im Template.

## Windows-Hosts

Verbindung in `group_vars/windows.yml` (`ansible_connection: winrm`, `ansible_winrm_transport: ntlm`), Benutzer und Passwort
als Credential vom Typ **Windows (WinRM)**, im Job-Template das Zielsystem **Windows** und das Credential wählen.
Zeigt `winrm enumerate winrm/config/listener` nur HTTP, braucht es `ansible_port: 5985` oder einen HTTPS-Listener. `ansible.windows` gehört in `collections/requirements.yml`. Zuerst mit `ansible.windows.win_ping` testen.

## Repositorys

- **Inhalt und Struktur** (Ordner-Symbol in der Liste) zeigt Dateien, Playbooks, Rollen und Suchpfade. **Prüfung** meldet
  Rollen, die beim Job fehlen würden, und Einstellungen der `ansible.cfg`, die nicht wirken. Nichts wird ausgeführt.
- **ansible-lint** prüft das ganze Repository als eigener Job, ohne Hosts, SSH-Keys und Vault-Passwort. Ein Klick auf einen
  Befund öffnet die Datei an der Stelle. Regeln und Ausnahmen (`exclude_paths`) stehen in `.ansible-lint` im Repository. Private Collections mit Token werden dafür nicht installiert.
- **Submodule und Git LFS** beim Repository einschalten. Submodule müssen auf demselben Git-Server liegen, nur er bekommt
  Token oder Schlüssel des Repositorys.
- Gelesen wird nur die `ansible.cfg` im Hauptordner; Pfade ausserhalb des Repositorys werden ignoriert.
- Die Ansicht liest höchstens 5000 Dateien und 6 MB Text. Jobs laden immer alles.

Weitere Themen (OIDC, LDAP, externe Secrets, dynamische Inventories, Webhooks, Monitoring) stehen in der
[englischen Anleitung](../operations/installation-k3s-debian13.md).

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
