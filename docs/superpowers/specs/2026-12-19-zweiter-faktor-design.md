# Zweiter Faktor: OTP-App, Sicherheitsschlüssel (YubiKey), Smartcard

Stand 19.12.2026, Entscheidungen von icloudal: zweiter Faktor für alle Pflicht, Smartcard mit jeder CA

## Ziel

Niemand kommt mit einem gestohlenen Passwort allein in Tachyon. Wer Playbooks auf Servern startet, muss
nachweisen, dass er ein Gerät besitzt: Handy mit OTP-App, YubiKey oder Smartcard

## Ablauf

1. Anmeldung mit Benutzername und Passwort (unverändert, inkl. Sperre nach Fehlversuchen)
2. Hat die Person einen Faktor eingerichtet: Zwischenschritt «Anmeldung bestätigen», erst danach ist sie angemeldet.
   Vorher gibt es keine Django-Sitzung, nur einen kurzlebigen Merker (5 Minuten) in der Sitzung
3. Hat sie noch keinen: Sie wird angemeldet, darf aber nur die Einrichtungsseite und Abmelden aufrufen, bis ein
   Faktor eingerichtet ist (Middleware). Alle anderen Adressen leiten dorthin um
4. Smartcard: eigener Knopf «Mit Smartcard anmelden». Zertifikat und PIN der Karte ersetzen Passwort und zweiten
   Faktor (Besitz + Wissen)

## Faktoren

- OTP-App (RFC 6238, 6 Ziffern, 30 Sekunden, SHA-1 für App-Kompatibilität): pyotp. Geheimnis 160 Bit,
  verschlüsselt wie Zugangsdaten (AES-256-GCM, AAD an Benutzer gebunden). Zeitfenster ±1 Schritt. Ein Code gilt
  nur einmal: der zuletzt angenommene Zeitschritt wird gespeichert, kleinere oder gleiche werden abgelehnt
  (Prüfen und Speichern in einer Transaktion mit Zeilensperre). Einrichtung erst gültig, wenn ein Code bestätigt
  wurde. QR-Code als SVG auf dem Server erzeugt (segno), keine externen Dienste
- Sicherheitsschlüssel (FIDO2/WebAuthn, z. B. YubiKey 5): Bibliothek webauthn (Duo Labs). Mehrere Schlüssel pro
  Person, jeder mit Namen. User Verification «preferred», Signaturzähler wird geprüft. Funktioniert nur über HTTPS
  oder auf localhost (Vorgabe der Browser)
- Smartcard (PIV-Zertifikat, auch YubiKey im PIV-Modus): Traefik verlangt das Client-Zertifikat
  (VerifyClientCertIfGiven, CA-Zertifikate als Secret) und reicht es per Header weiter. Tachyon vertraut dem Header
  nur von TACHYON_TRUSTED_PROXIES, prüft Signatur, Gültigkeit und Aussteller selbst gegen die hinterlegten CAs
  und ordnet über den SHA-256-Fingerabdruck einem Benutzer zu. Administratoren hinterlegen beliebig viele CAs
  (AD CS, eigene CA, Konzern-PKI)
- Wiederherstellungscodes: 10 Stück, je 10 Zeichen, nur als Hash gespeichert, jeder genau einmal gültig,
  werden nur direkt nach dem Erzeugen angezeigt

## Sicherheit

- Fehlversuche beim zweiten Faktor zählen in dieselbe Sperre wie Passwort-Fehlversuche
- Alles im Prüfprotokoll: Einrichtung, Entfernen, Anmeldung mit welchem Faktor, Fehlversuche, Codes neu erzeugt
- Administratoren können die Faktoren einer Person zurücksetzen (z. B. Handy verloren), nicht selbst einsehen
- Der letzte Faktor kann nicht entfernt werden, solange die Pflicht gilt
- Kein «Gerät merken»: jede Anmeldung verlangt den zweiten Faktor

## Reihenfolge

1. OTP-App mit Wiederherstellungscodes, Pflicht-Einrichtung, Zwischenschritt beim Login, Admin-Zurücksetzen
2. Sicherheitsschlüssel (WebAuthn)
3. Smartcard (Traefik-mTLS im Helm-Chart, CA-Verwaltung, Zertifikat-Zuordnung)
