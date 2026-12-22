# Praxistest in k3s (WSL)

Checkliste für die Teile, die nur im Cluster laufen und bisher nur automatisch getestet sind. Voraussetzung: die
Lernumgebung aus [k3s-lab-wsl.md](../operations/k3s-lab-wsl.md) läuft, Tachyon ist unter `https://tachyon.localhost`
erreichbar. Installation, ein Job im eigenen Pod, Backup und Restore sowie die Sperre zur Datenbank prüft auch GitHub Actions bei
jedem Push (`.github/workflows/k3s.yml`). Jeder Schritt nennt das erwartete Ergebnis; weicht etwas ab, die Ausgabe des Befehls notieren.

## 1. Chart und Images prüfen

```bash
cd ~/Tachyon
helm lint deploy/helm/tachyon
helm template t deploy/helm/tachyon --set host=tachyon.localhost > /tmp/tachyon.yaml
grep -n "tachyon-runner-cache\|TACHYON_METRICS_TOKEN\|TACHYON_RUNNER_CACHE_CLAIM" /tmp/tachyon.yaml
```

Erwartet: `helm lint` meldet `0 chart(s) failed`; im gerenderten YAML stehen das PVC `tachyon-runner-cache`, die
Variable `TACHYON_RUNNER_CACHE_CLAIM` in der ConfigMap und `TACHYON_METRICS_TOKEN` (optional aus dem Secret).

```bash
docker build -f deploy/Dockerfile        -t tachyon:test .
docker build -f deploy/Dockerfile.runner -t tachyon-runner:test .
docker save tachyon:test tachyon-runner:test | sudo k3s ctr images import -
helm upgrade tachyon deploy/helm/tachyon -n tachyon --reuse-values \
  --set image.tag=test --set runnerImage.tag=test
kubectl -n tachyon rollout status deploy/tachyon-web
kubectl -n tachyon-runs get pvc tachyon-runner-cache
```

Erwartet: beide Images bauen ohne Fehler, die Migration läuft (Job `tachyon-migrate` «Completed»), das PVC ist
`Bound`.

## 2. Requirements-Cache

1. Ein Job-Template mit `collections/requirements.yml` im Repository zweimal nacheinander starten.
2. Im Output des ersten Jobs: `Installiere …`. Im zweiten: `[Tachyon] Abhängigkeiten aus dem Cache des Projekts
   (geprüft)`.
3. Manipulation prüfen:

```bash
kubectl -n tachyon-runs run cache-edit --rm -it --image=busybox --overrides='
{"spec":{"volumes":[{"name":"c","persistentVolumeClaim":{"claimName":"tachyon-runner-cache"}}],
"containers":[{"name":"x","image":"busybox","stdin":true,"tty":true,"volumeMounts":[{"name":"c","mountPath":"/cache"}]}]}}' -- sh
# im Pod: eine Datei unter /cache/project-*/<key>/collections ändern, dann exit
```

4. Den Job ein drittes Mal starten. Erwartet: erneut `Installiere …` (die Prüfsumme stimmt nicht mehr).

## 3. Facts

1. Im Job-Template unter **Ausführung** «Facts speichern» anhaken, Playbook mit `gather_facts: true` starten.
2. **Hosts** › einen Host öffnen. Erwartet: Karte «Facts» mit System, Kernel, IPv4; «Alle Facts (JSON)» klappt auf.

## 4. Prometheus `/metrics`

```bash
TOKEN=$(openssl rand -hex 32)
kubectl -n tachyon patch secret tachyon-secrets --type merge -p "{\"stringData\":{\"TACHYON_METRICS_TOKEN\":\"$TOKEN\"}}"
kubectl -n tachyon rollout restart deploy/tachyon-web && kubectl -n tachyon rollout status deploy/tachyon-web
curl -sk https://tachyon.localhost/metrics -o /dev/null -w "%{http_code}\n"                      # 401
curl -sk -H "Authorization: Bearer $TOKEN" https://tachyon.localhost/metrics | head -20         # Kennzahlen
```

Erwartet: ohne Token `401`, mit Token Zeilen wie `tachyon_jobs_running 0` und `tachyon_jobs_finished_total{…}`.

## 5. Provisioning-Callback hinter dem Ingress

1. In einem statischen Inventory einen Host mit der IP eintragen, von der der Aufruf kommt
   (z. B. `wsl-test ansible_host=<IP>`).
2. Job-Template öffnen › **Callback einschalten**, URL und Schlüssel kopieren.
3. Aufrufen:

```bash
curl -sk -X POST -H "X-Tachyon-Key: <Schlüssel>" https://tachyon.localhost/callback/<uuid>
```

Erwartet: `{"run": …, "host": "wsl-test"}` und ein neuer Job nur für diesen Host. Kommt `400 host not in inventory`
mit einer IP des Ingress (z. B. `10.42.x.x`), sieht Tachyon nicht die echte Adresse. Das Chart vertraut dem
Pod-Netz (`cluster.podCidr`, Standard `10.42.0.0/16`) als Proxy; prüfen, ob Traefik in diesem Netz läuft und
`X-Forwarded-For` setzt, sonst `--set cluster.podCidr=…` anpassen und erneut testen. Ein zweiter Aufruf, solange
der Job läuft, ergibt `409`.

## 6. Apply-Sperre im Workflow

1. Im Job-Template «Apply erst nach Check-Mode» auf `24` setzen.
2. Workflow mit Schritt 1 «Template, Check-Mode» und Schritt 2 «Template, Apply» anlegen und starten.
3. Erwartet: Schritt 1 läuft, danach Schritt 2. Ein Workflow nur mit dem Apply-Schritt endet sofort mit «Fehlgeschlagen»
   und der Meldung «Apply ist gesperrt …».

## 7. Gleichzeitige Jobs und lange Ausgaben

1. Im Job-Template «Gleichzeitige Jobs erlauben» ausschalten, zweimal schnell hintereinander starten. Erwartet: der
   zweite Job bleibt «Wartend» mit dem Hinweis «Wartet, bis Job #… fertig ist» und startet danach von selbst.
2. Ein Playbook mit sehr viel Output starten (z. B. `debug` in einer Schleife über 20 000 Einträge). Erwartet: die
   Job-Seite bleibt flüssig, oben steht «Gezeigt werden die letzten 5000 Zeilen», der Download enthält alles.

## 8. Backup zurückspielen

**Administration › Backups › Backup erstellen**, danach das Backup über **Wiederherstellen** einspielen. Erwartet:
Anmeldung funktioniert weiter, Credentials lassen sich in Jobs verwenden (gleiche `TACHYON_ENCRYPTION_KEYS`).
Im Test hier wurde ein Backup in eine leere Datenbank eingespielt: alle 44 Tabellen mit identischer Zeilenzahl.

## 9. Runner-Profil (eigene Knoten)

```bash
kubectl label node <knoten> tachyon/zone=test
```

1. **Administration › Runner-Profile › Neues Profil**: nodeSelector `tachyon/zone: test`, ein Projekt ankreuzen.
2. Einen Job dieses Projekts starten und während er läuft prüfen:

```bash
kubectl -n tachyon-runs get pods -L tachyon/project,tachyon/runner-profile -o wide
```

Erwartet: der Pod läuft auf `<knoten>` und trägt beide Labels. Ein Profil mit einem Label, das kein Knoten hat,
lässt den Job «Wartend»; nach dem Zeitlimit endet er mit «Der Lauf-Pod ist nicht gestartet».

Jeder Job-Pod sieht im Requirements-Cache nur den Ordner seines Projekts (`/cache/project-<id>`).

## 10. Kombiniertes Inventory

1. Zwei statische Inventories `a` (`[web]` mit einem Host) und `b` (`[db]` mit einem Host) anlegen.
2. Inventory der Art **Kombiniert** mit beiden Quellen und Filter `web` anlegen, ein Job-Template damit starten.
3. Erwartet: das Playbook läuft nur auf dem Host aus `a`. Filter `gibtsnicht`: der Job endet vor Ansible mit
   «Keine Hosts».

## 11. Apply auf dem geprüften Commit

1. Apply-Sperre wie in Abschnitt 6 einschalten, Check-Mode starten, danach einen neuen Commit auf den Branch pushen.
2. Apply starten. Erwartet: der Job endet mit «Der Branch steht nicht mehr auf dem geprüften Commit …».
3. Check-Mode erneut starten, danach geht Apply.

## 12. Worker-Absturz

1. Ein Playbook mit `pause: seconds=300` starten und den Worker hart beenden:
   `kubectl -n tachyon delete pod -l app.kubernetes.io/name=tachyon-worker --grace-period=0 --force`
2. Erwartet: nach rund drei Minuten endet der Job als Fehler mit «Der Worker hat sich während des Jobs beendet», der Pod in
   `tachyon-runs` ist weg, wartende Jobs laufen an.

## 13. Wartungsfenster und ansible-lint

1. Unter «Zeitpläne» eine Sperrzeit für jetzt anlegen und Apply starten. Erwartet: Meldung mit Name und Ende der Sperrzeit,
   kein Job. Check-Mode startet normal. Danach die Sperrzeit löschen.
2. Im Repository «Prüfen» bei ansible-lint klicken. Erwartet: ein Job läuft durch, die Befunde stehen im Repository.

## 14. Submodule, Git LFS und mehrere SSH-Keys

1. Beim Repository «Git-Submodule laden» bzw. «Git-LFS-Dateien laden» einschalten und einen Job starten, der sie braucht.
2. Im Job-Template einen zweiten Schlüssel unter «Weitere SSH-Keys» anhaken und einen Host verwenden, der nur diesen kennt.
