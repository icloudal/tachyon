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
    kind: str = "text"  # text, secret, bool, int, choice, list, pem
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
        ],
    ),
    (
        "backups",
        _("Backups"),
        "",
        [
            Item("TACHYON_BACKUP_KEEP", _("Anzahl aufbewahrter Backups"), "int"),
            Item(
                "TACHYON_BEAT_BACKUP",
                _("Tägliches Backup um 02:17"),
                "bool",
                _("In Kubernetes macht das der CronJob des Helm-Charts"),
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
