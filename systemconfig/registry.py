"""Welche Einstellungen in der Oberfläche geändert werden dürfen.

Der Schlüssel ist immer der Name der Umgebungsvariable: steht sie auf dem Server (nicht leer), gilt sie und das
Feld ist in der Oberfläche gesperrt. Alles, was vor der Datenbank gebraucht wird, Schlüssel, Domains, die
Ausführung und die 2FA-Pflicht bleiben bewusst nur auf dem Server (siehe docs/architecture.md)."""

from dataclasses import dataclass, field

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    kind: str = "text"  # text, secret, bool, int, choice, list, pem, time
    help: str = ""
    choices: tuple = field(default_factory=tuple)
    placeholder: str = ""


GROUPS = [
    (
        "smtp",
        _("E-Mail (SMTP)"),
        _("Für Benachrichtigungen per E-Mail. Ohne Server sind E-Mail-Kanäle ausgeschaltet."),
        [
            Item("TACHYON_SMTP_HOST", _("Server"), placeholder="smtp.firma.ch"),
            Item("TACHYON_SMTP_PORT", _("Port"), "int", _("Leer: 587, bei SSL 465")),
            Item("TACHYON_SMTP_SECURITY", _("Verschlüsselung"), "choice", choices=("starttls", "ssl", "none")),
            Item("TACHYON_SMTP_USER", _("Benutzer")),
            Item("TACHYON_SMTP_PASSWORD", _("Passwort"), "secret"),
            Item("TACHYON_SMTP_FROM", _("Absender"), placeholder="tachyon@firma.ch"),
        ],
    ),
    (
        "oidc",
        _("Single Sign-on (OpenID Connect)"),
        _("Microsoft Entra ID, Keycloak oder GitLab. Ohne Issuer ausgeschaltet."),
        [
            Item("TACHYON_OIDC_NAME", _("Name auf dem Anmeldeknopf"), placeholder="Microsoft"),
            Item("TACHYON_OIDC_ISSUER", _("Issuer"), placeholder="https://login.microsoftonline.com/<tenant>/v2.0"),
            Item(
                "TACHYON_OIDC_METADATA_URL",
                _("Metadaten-URL"),
                help=_("Leer: <Issuer>/.well-known/openid-configuration"),
            ),
            Item("TACHYON_OIDC_CLIENT_ID", _("Client-ID")),
            Item("TACHYON_OIDC_CLIENT_SECRET", _("Client-Secret"), "secret"),
            Item("TACHYON_OIDC_SCOPES", _("Scopes"), placeholder="openid email profile"),
            Item("TACHYON_OIDC_USERNAME_CLAIM", _("Claim für den Benutzernamen"), placeholder="preferred_username"),
            Item("TACHYON_OIDC_GROUPS_CLAIM", _("Claim für Gruppen (Teams)"), placeholder="groups"),
            Item(
                "TACHYON_OIDC_ALLOWED_DOMAINS",
                _("Erlaubte E-Mail-Domains"),
                "list",
                _("Durch Komma getrennt, leer = alle"),
            ),
            Item("TACHYON_OIDC_CREATE_USERS", _("Konten beim ersten Login anlegen"), "bool"),
        ],
    ),
    (
        "ldap",
        _("LDAP / Active Directory"),
        _(
            "Anmeldung mit Konten aus dem Verzeichnis, danach mit dem zweiten Faktor von Tachyon. "
            "Ohne URL ausgeschaltet."
        ),
        [
            Item("TACHYON_LDAP_NAME", _("Name auf der Anmeldeseite"), placeholder="Active Directory"),
            Item("TACHYON_LDAP_TYPE", _("Art"), "choice", choices=("ad", "generic")),
            Item("TACHYON_LDAP_URL", _("URL"), placeholder="ldaps://dc01.firma.local"),
            Item("TACHYON_LDAP_STARTTLS", _("StartTLS (bei ldap://)"), "bool"),
            Item(
                "TACHYON_LDAP_CA_PEM",
                _("CA-Zertifikat (PEM)"),
                "pem",
                _("Nur nötig, wenn die interne CA nicht im System bekannt ist"),
            ),
            Item("TACHYON_LDAP_BIND_DN", _("Dienstkonto (Bind-DN)")),
            Item("TACHYON_LDAP_BIND_PASSWORD", _("Passwort des Dienstkontos"), "secret"),
            Item("TACHYON_LDAP_USER_BASE", _("Suchbasis für Benutzer"), placeholder="OU=Benutzer,DC=firma,DC=local"),
            Item("TACHYON_LDAP_USER_FILTER", _("Filter"), help=_("Leer: Standard der Art, braucht {username}")),
            Item("TACHYON_LDAP_USERNAME_ATTR", _("Attribut Benutzername")),
            Item("TACHYON_LDAP_ID_ATTR", _("Attribut für die feste ID")),
            Item("TACHYON_LDAP_REQUIRED_GROUP", _("Nur Mitglieder dieser Gruppe (DN)")),
        ],
    ),
    (
        "jobs",
        _("Jobs"),
        _("Grenzen für Jobs und Ad-hoc-Befehle."),
        [
            Item("TACHYON_ADHOC_MODULES", _("Erlaubte Ad-hoc-Module"), "list", _("Durch Komma getrennt")),
            Item(
                "TACHYON_RUN_CPU_LIMIT",
                _("CPU pro Job-Pod"),
                help=_("Kubernetes-Angabe, z. B. 1 oder 500m"),
                placeholder="1",
            ),
            Item(
                "TACHYON_RUN_MEMORY_LIMIT",
                _("Arbeitsspeicher pro Job-Pod"),
                help=_("Kubernetes-Angabe, z. B. 1Gi"),
                placeholder="1Gi",
            ),
            Item(
                "TACHYON_REQUIREMENTS_CACHE_HOURS",
                _("Cache für requirements.yml (Stunden)"),
                "int",
                _("Installierte Collections und Rollen so lange wiederverwenden. 0: bei jedem Job neu installieren"),
                placeholder="24",
            ),
            Item(
                "TACHYON_OUTPUT_KEEP_DAYS",
                _("Job-Output löschen nach (Tage)"),
                "int",
                _("0: nie löschen"),
                placeholder="0",
            ),
            Item(
                "TACHYON_JOB_KEEP_DAYS",
                _("Jobs löschen nach (Tage)"),
                "int",
                _("0: nie löschen"),
                placeholder="0",
            ),
        ],
    ),
    (
        "backups",
        _("Backups"),
        "",
        [
            Item(
                "TACHYON_BEAT_BACKUP",
                _("Tägliches Backup"),
                "bool",
                _("Automatisch einmal pro Tag. In Kubernetes startet es der CronJob des Helm-Charts"),
            ),
            Item(
                "TACHYON_BACKUP_TIME",
                _("Uhrzeit des Backups"),
                "time",
                _("Zeitzone von Tachyon. Das Backup startet spätestens 15 Minuten danach"),
                placeholder="02:17",
            ),
            Item(
                "TACHYON_BACKUP_KEEP",
                _("Neuste Backups behalten"),
                "int",
                _("So viele Backups bleiben höchstens auf diesem Server (1 bis 10), ältere löscht Tachyon"),
                placeholder="10",
            ),
        ],
    ),
    (
        "monitoring",
        _("Monitoring"),
        _("Prometheus liest die Kennzahlen unter /metrics mit diesem Token. Leer: Endpunkt aus."),
        [
            Item(
                "TACHYON_METRICS_TOKEN",
                _("Token für /metrics"),
                "secret",
                _("Mindestens 32 Zeichen, z. B. mit «openssl rand -hex 32»"),
            ),
        ],
    ),
    (
        "targets",
        _("Erlaubte Ziele"),
        _("Schützt vor Anfragen ins interne Netz."),
        [
            Item("TACHYON_GIT_ALLOWED_HOSTS", _("Git-Server"), "list", _("Durch Komma getrennt, leer = alle")),
            Item(
                "TACHYON_NOTIFY_ALLOWED_HOSTS",
                _("Erlaubte Ziele für Webhook-Benachrichtigungen"),
                "list",
                _("Domains durch Komma getrennt"),
            ),
        ],
    ),
]

ITEMS = {i.key: i for _g, _l, _d, items in GROUPS for i in items}
SECRET_KEYS = {k for k, i in ITEMS.items() if i.kind == "secret"}


# Erklärung hinter dem Info-Symbol: was in das Feld gehört, mit Beispiel
TIPS = {
    "TACHYON_SMTP_HOST": _(
        "Name oder IP des Mailservers, über den Tachyon E-Mails verschickt, z. B. smtp.office365.com oder "
        "der interne Relay-Server"
    ),
    "TACHYON_SMTP_PORT": _(
        "Port des Mailservers. Üblich: 587 mit STARTTLS, 465 mit SSL, 25 für ein internes Relay ohne Anmeldung"
    ),
    "TACHYON_SMTP_SECURITY": _(
        "starttls: Verbindung wird nach dem Start verschlüsselt (Port 587). ssl: von Anfang an verschlüsselt "
        "(Port 465). none: unverschlüsselt, nur im internen Netz"
    ),
    "TACHYON_SMTP_USER": _(
        "Konto für die Anmeldung am Mailserver, oft die Absenderadresse. Leer, wenn der Server keine Anmeldung verlangt"
    ),
    "TACHYON_SMTP_PASSWORD": _("Passwort des Mailkontos. Wird verschlüsselt gespeichert und nie wieder angezeigt"),
    "TACHYON_SMTP_FROM": _(
        "Adresse, die als Absender in den E-Mails steht. Der Mailserver muss diese Adresse erlauben"
    ),
    "TACHYON_OIDC_NAME": _("Text auf dem Knopf der Anmeldeseite, z. B. «Microsoft» oder «Firmenkonto»"),
    "TACHYON_OIDC_ISSUER": _(
        "Adresse des Anmeldedienstes. Entra ID: https://login.microsoftonline.com/<Tenant-ID>/v2.0, "
        "Keycloak: https://<server>/realms/<realm>, GitLab: https://<gitlab-server>"
    ),
    "TACHYON_OIDC_METADATA_URL": _(
        "Nur ausfüllen, wenn die Metadaten nicht unter <Issuer>/.well-known/openid-configuration liegen"
    ),
    "TACHYON_OIDC_CLIENT_ID": _(
        "Kennung der App-Registrierung beim Anmeldedienst (Entra ID: «Anwendungs-ID (Client)»)"
    ),
    "TACHYON_OIDC_CLIENT_SECRET": _(
        "Geheimer Schlüssel der App-Registrierung. Als Weiterleitungs-URL dort "
        "<Tachyon-Adresse>/anmelden/oidc/callback eintragen"
    ),
    "TACHYON_OIDC_SCOPES": _("Welche Angaben Tachyon anfragt. Meist reicht «openid email profile»"),
    "TACHYON_OIDC_USERNAME_CLAIM": _(
        "Feld im Token, das zum Benutzernamen in Tachyon wird. Leer: preferred_username (Entra ID: UPN)"
    ),
    "TACHYON_OIDC_GROUPS_CLAIM": _(
        "Feld im Token mit den Gruppen der Person. Damit ordnet Tachyon sie automatisch Teams zu. Leer: groups"
    ),
    "TACHYON_OIDC_ALLOWED_DOMAINS": _(
        "Nur Konten dieser Domains dürfen sich anmelden, z. B. «firma.ch». Mehrere durch Komma trennen"
    ),
    "TACHYON_OIDC_CREATE_USERS": _(
        "Ja: Wer sich zum ersten Mal anmeldet, bekommt automatisch ein Konto (ohne Projekte). Nein: Konten "
        "legt die Administration vorher an"
    ),
    "TACHYON_LDAP_NAME": _("Text auf der Anmeldeseite, z. B. «Active Directory» oder «Firmenkonto»"),
    "TACHYON_LDAP_TYPE": _(
        "ad: Microsoft Active Directory (Benutzername sAMAccountName, verschachtelte Gruppen). generic: "
        "OpenLDAP, 389 DS, FreeIPA (Benutzername uid)"
    ),
    "TACHYON_LDAP_URL": _(
        "Adresse des Domänencontrollers. Empfohlen ldaps://dc01.firma.local (Port 636, verschlüsselt)"
    ),
    "TACHYON_LDAP_STARTTLS": _(
        "Nur bei einer Adresse mit ldap:// (Port 389): Ja verschlüsselt die Verbindung nach dem Start. Bei "
        "ldaps:// nicht nötig"
    ),
    "TACHYON_LDAP_CA_PEM": _(
        "Zertifikat der internen Zertifizierungsstelle im PEM-Format (beginnt mit -----BEGIN "
        "CERTIFICATE-----). Ohne passendes Zertifikat lehnt Tachyon die Verbindung ab"
    ),
    "TACHYON_LDAP_BIND_DN": _(
        "Dienstkonto, mit dem Tachyon Benutzer sucht, z. B. "
        "CN=svc-tachyon,OU=Dienstkonten,DC=firma,DC=local. Leserechte reichen"
    ),
    "TACHYON_LDAP_BIND_PASSWORD": _(
        "Passwort des Dienstkontos. Wird verschlüsselt gespeichert und nie wieder angezeigt"
    ),
    "TACHYON_LDAP_USER_BASE": _(
        "Ab dieser OU sucht Tachyon nach Benutzern (inkl. Unter-OUs), z. B. OU=Benutzer,DC=firma,DC=local"
    ),
    "TACHYON_LDAP_USER_FILTER": _(
        "Leer lassen passt meistens. AD-Standard: (&(objectClass=user)(sAMAccountName={username})). "
        "{username} ist der eingegebene Name"
    ),
    "TACHYON_LDAP_USERNAME_ATTR": _("Leer lassen passt meistens. Standard: sAMAccountName (AD) oder uid (generic)"),
    "TACHYON_LDAP_ID_ATTR": _(
        "Feste ID, die sich bei Umbenennungen nicht ändert. Leer lassen: objectGUID (AD) oder entryUUID (generic)"
    ),
    "TACHYON_LDAP_REQUIRED_GROUP": _(
        "Nur Mitglieder dieser Gruppe dürfen sich anmelden (auch verschachtelt in AD), z. B. "
        "CN=Tachyon-Benutzer,OU=Gruppen,DC=firma,DC=local. Leer: alle Benutzer der Suchbasis"
    ),
    "TACHYON_ADHOC_MODULES": _(
        "Ansible-Module, die bei Ad-hoc-Befehlen erlaubt sind, z. B. ping, setup, service, shell. Leer: "
        "sichere Standardliste"
    ),
    "TACHYON_RUN_CPU_LIMIT": _("Höchstens so viel CPU darf ein Job verbrauchen. 1 = ein Kern, 500m = ein halber Kern"),
    "TACHYON_RUN_MEMORY_LIMIT": _(
        "Höchstens so viel Arbeitsspeicher darf ein Job verbrauchen, z. B. 512Mi oder 2Gi. Bei zu wenig "
        "bricht Kubernetes den Job ab"
    ),
    "TACHYON_REQUIREMENTS_CACHE_HOURS": _(
        "Collections und Rollen aus requirements.yml werden so lange wiederverwendet statt bei jedem Job neu "
        "geladen. 0 schaltet den Cache aus"
    ),
    "TACHYON_OUTPUT_KEEP_DAYS": _(
        "Löscht jede Nacht den Output älterer Jobs. Der Job selbst bleibt mit Status, Dauer und Ergebnis pro Host "
        "erhalten. Gelöschter Output lässt sich nur aus einem Backup zurückholen"
    ),
    "TACHYON_JOB_KEEP_DAYS": _(
        "Löscht jede Nacht ältere Jobs ganz, auch aus dem Verlauf der Hosts und der Übersicht. Der letzte Check-Mode- "
        "und Apply-Job jedes Templates und das Prüfprotokoll bleiben erhalten"
    ),
    "TACHYON_BEAT_BACKUP": _(
        "Ja: Tachyon erstellt einmal pro Tag ein verschlüsseltes Backup der Datenbank. Nein: nur noch Backups von Hand"
    ),
    "TACHYON_BACKUP_TIME": _("Uhrzeit für das tägliche Backup, am besten nachts, wenn keine Jobs laufen"),
    "TACHYON_BACKUP_KEEP": _(
        "So viele Backups bleiben gespeichert (1 bis 10). Beim nächsten Backup wird das älteste gelöscht"
    ),
    "TACHYON_METRICS_TOKEN": _(
        "Prometheus schickt dieses Token als «Authorization: Bearer …». Leer: /metrics ist ausgeschaltet"
    ),
    "TACHYON_GIT_ALLOWED_HOSTS": _(
        "Nur von diesen Servern dürfen Repositories geklont werden, z. B. gitlab.firma.ch, github.com. Leer: alle"
    ),
    "TACHYON_NOTIFY_ALLOWED_HOSTS": _(
        "Nur an diese Domains darf Tachyon Benachrichtigungen schicken (Teams, Slack, Webhooks). Schützt "
        "davor, Daten an fremde Server zu senden"
    ),
}
