# Ansible-Web-App für Teams – Entwurf (18.12.2026)

Arbeitstitel: «Ansible Toolbox» (Name noch offen, an einer Stelle änderbar). Autor: icloudal. Eigenes Logo.
Ersetzt den Entwurf vom 17.12. (Windows-App): der Nutzer will eine Team-Web-App.

## Absicht und Warum
Ein ganzes Team führt Ansible-Playbooks über eine Weboberfläche aus. Playbooks kommen aus GitLab oder Azure DevOps.
Jeder Lauf ist isoliert und nachvollziehbar. Betrieb auf k3s (Entscheidung 18.12.: Nutzer folgt der Empfehlung k3s statt Docker Compose).
Docker Compose bleibt für die lokale Entwicklung. Ein späterer Umzug auf AKS ist möglich (zertifiziertes Kubernetes).
Eigenes Produkt des Nutzers (Lernziel Python, Django, Sicherheit), Funktionsumfang mindestens wie Semaphore UI Pro.

## Ziele
- Funktionsgleichheit mit Semaphore Pro, danach mehr (siehe Stufen)
- Sicherheit vor Bequemlichkeit: kein Klartext-Geheimnis in DB, Logs oder Repos; kein Docker-Socket in App-Containern
- Reproduzierbare Läufe: frischer Container je Lauf, Git-Klon auf festem Commit, Commit im Verlauf gespeichert
- Für Einsteiger verständlich: Hilfetexte, Testlauf vor echtem Lauf

## Nicht-Ziele
- Keine Hochverfügbarkeit in Stufe 1–3
- Kein Terraform/OpenTofu (dafür gibt es die Terraform Toolbox)

## Anti-Ziele
- Läufe, die Host oder andere Läufe beeinflussen können
- Ein Admin-Konto mit Standardpasswort, offene Verwaltungszugänge (Kubernetes-API, Datenbank) im Internet
- Sicherheitsfunktionen von Ansible standardmäßig abgeschaltet (z. B. host_key_checking)

## Ansätze (entschieden)
- Oberfläche: Django + HTMX (gewählt) statt REST-API + SPA. REST-API zusätzlich für Automatisierung
- Isolierung: je Lauf ein Kubernetes-Job auf k3s mit ansible-runner im Execution Environment (gewählt 18.12.).
  Verworfen: rootless Podman im Container unter Docker Compose (Risiko nested containers), Docker-Socket in App (Host-Zugriff laut Docker-Doku)
- Ausführung hinter einer Schnittstelle «Executor»: Kubernetes-Umsetzung für den Betrieb, lokale Umsetzung (Podman/Docker) nur für Entwicklung und Tests

## Ziel-Server
Debian 13 «trixie», 4 CPU, 4 GB RAM, Nutzer hat sudo. Wegen 4 GB: einstellbare Grenze gleichzeitiger Läufe (Standard 1), Ressourcengrenzen für alle Pods; 8 GB empfohlen für Team-Betrieb.

## Architektur (k3s)
| Baustein | Aufgabe |
|---|---|
| web (Deployment) | Django (ASGI für WebSockets) |
| worker (Deployment) | Celery: Git-Klone, Planung, Benachrichtigungen |
| executor | Teil des Workers: legt je Lauf einen Kubernetes-Job an (eigenes ServiceAccount nur mit Rechten auf Jobs/Pods/Secrets im Lauf-Namespace) |
| Lauf-Pods | Namespace «runs»: Execution Environment, ohne Root, beliebige UID (OpenShift-tauglich), readOnlyRootFilesystem, keine Capabilities, seccomp RuntimeDefault, Ressourcengrenzen, activeDeadlineSeconds, NetworkPolicy (kein Zugriff auf DB/Redis/Kubernetes-API, nur Ziel-Hosts und Git) |
| db | PostgreSQL (StatefulSet mit Persistent Volume, Backup per CronJob) |
| redis | Queue, Channels-Layer |
| Ingress | Traefik (bei k3s dabei) + cert-manager für Let's Encrypt; Nginx Proxy Manager entfällt |

Auslieferung als Helm-Chart. Geheimnisse der App als Kubernetes-Secrets (k3s: Verschlüsselung der Secrets im Datenspeicher einschalten).
Docker Compose nur für die lokale Entwicklung.

## Datenmodell (Kern)
Organisation → Projekt → Repository (Git-URL, Branch, Zugang), Inventar (statisch, aus Repo, dynamisch),
Zugangsdaten (SSH-Schlüssel, Passwort, Vault-Passwort, Token; verschlüsselt mit AES-GCM, Schlüssel außerhalb der DB),
Umgebung (Variablen), Vorlage (Playbook, Inventar, Zugangsdaten, Limit, Tags, Prüfpflicht),
Lauf (Commit, Parameter, Status, Ausgabe, Dauer, Auslöser).
Benutzer, Teams, Rollen pro Projekt (Owner, Manager, Ausführer, Gast), Prüfprotokoll (nur anhängen).

## Ablauf eines Laufs
1. Nutzer startet Vorlage (oder Zeitplan/Webhook) → Rechteprüfung → Lauf in der Queue
2. Worker klont das Repo auf festen Commit in ein Lauf-Verzeichnis, Zugangsdaten nur für die Laufzeit (tmpfs)
3. Executor legt einen Kubernetes-Job an; Repo und Zugangsdaten kommen über ein kurzlebiges Secret und einen Init-Container (Klon auf festen Commit)
4. Ausgabe live per WebSocket, Geheimnisse in der Ausgabe maskiert; am Ende Verzeichnis und Container gelöscht

## Stufen
0. Grundlage: k3s auf dem Ziel-Server installieren (Schritt-für-Schritt-Anleitung), Test-Job mit allen Sicherheitsvorgaben, NetworkPolicy prüfen
1. Gleichstand Semaphore Community: lokale Anmeldung, Projekte, Repos (GitLab/Azure DevOps/allgemein, HTTPS-Token oder SSH-Deploy-Key),
   Inventare, verschlüsselte Zugangsdaten, Umgebungen, Vorlagen, Läufe mit Live-Ausgabe, Verlauf, Rollen pro Projekt, REST-API,
   Benachrichtigungen (E-Mail, Teams/Slack), Aktivitätsprotokoll, Helm-Chart + Betriebsanleitung
2. Gleichstand Pro: OIDC (Entra ID, Keycloak, GitLab), TOTP-2FA, LDAP/AD, Runner pro Projekt und Tag-Routing,
   HashiCorp Vault / OpenBao, Azure Key Vault, Export des Prüfprotokolls, Lauf-Zusammenfassung
3. Mehr als Pro: Vier-Augen-Freigaben, Pflicht-Testlauf (--check --diff) vor echtem Lauf, Zeitpläne,
   eingehende Webhooks (GitLab/Azure DevOps), Drift-Erkennung, Rollen aus IdP-Gruppen, eigene Rollen

## Risiken
- NetworkPolicies: k3s setzt sie mit seinem eingebauten Controller durch; muss in Stufe 0 mit einem Negativtest bewiesen werden
- Betrieb von Kubernetes ist neu für den Nutzer: Stufe 0 liefert Anleitung für Installation, Updates und Backup
- Umfang: Stufe 1 allein ist ein großes Projekt; jede Stufe wird für sich ausgeliefert

## Qualität
pytest + pytest-django, Tests zuerst; Ruff; Bandit und pip-audit; Abhängigkeiten gepinnt mit Hashes;
`manage.py check --deploy` muss ohne Warnungen sein

## Dem Builder überlassen
Seitenaufbau, Logo-Gestaltung, Wortlaut der Hilfetexte, Wahl des ASGI-Servers
