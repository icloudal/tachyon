"""Which settings can be changed in the web interface.

The key is always the name of the environment variable: if it is set on the server (not empty), it applies and the
field is locked in the web interface. Everything that is needed before the database, keys, domains, the running of
jobs and the 2FA requirement deliberately stay on the server only (see docs/architecture.md)."""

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
        _("E-mail (SMTP)"),
        _("For e-mail notifications. Without a server, e-mail channels are off."),
        [
            Item("TACHYON_SMTP_HOST", _("Server"), placeholder="smtp.example.com"),
            Item("TACHYON_SMTP_PORT", _("Port"), "int", _("Empty: 587, with SSL 465")),
            Item("TACHYON_SMTP_SECURITY", _("Encryption"), "choice", choices=("starttls", "ssl", "none")),
            Item("TACHYON_SMTP_USER", _("User")),
            Item("TACHYON_SMTP_PASSWORD", _("Password"), "secret"),
            Item("TACHYON_SMTP_FROM", _("Sender"), placeholder="tachyon@example.com"),
        ],
    ),
    (
        "oidc",
        _("Single sign-on (OpenID Connect)"),
        _("Microsoft Entra ID, Keycloak or GitLab. Off without an issuer."),
        [
            Item("TACHYON_OIDC_NAME", _("Name on the sign-in button"), placeholder="Microsoft"),
            Item("TACHYON_OIDC_ISSUER", _("Issuer"), placeholder="https://login.microsoftonline.com/<tenant>/v2.0"),
            Item(
                "TACHYON_OIDC_METADATA_URL",
                _("Metadata URL"),
                help=_("Empty: <Issuer>/.well-known/openid-configuration"),
            ),
            Item("TACHYON_OIDC_CLIENT_ID", _("Client ID")),
            Item("TACHYON_OIDC_CLIENT_SECRET", _("Client secret"), "secret"),
            Item("TACHYON_OIDC_SCOPES", _("Scopes"), placeholder="openid email profile"),
            Item("TACHYON_OIDC_USERNAME_CLAIM", _("Claim for the username"), placeholder="preferred_username"),
            Item("TACHYON_OIDC_GROUPS_CLAIM", _("Claim for groups (teams)"), placeholder="groups"),
            Item(
                "TACHYON_OIDC_ALLOWED_DOMAINS",
                _("Allowed e-mail domains"),
                "list",
                _("Comma-separated, empty = all"),
            ),
            Item("TACHYON_OIDC_CREATE_USERS", _("Create accounts on first sign-in"), "bool"),
        ],
    ),
    (
        "ldap",
        _("LDAP / Active Directory"),
        _("Sign-in with directory accounts, then with Tachyon's second factor. Off without a URL."),
        [
            Item("TACHYON_LDAP_NAME", _("Name on the sign-in page"), placeholder="Active Directory"),
            Item("TACHYON_LDAP_TYPE", _("Type"), "choice", choices=("ad", "generic")),
            Item("TACHYON_LDAP_URL", _("URL"), placeholder="ldaps://dc01.example.local"),
            Item("TACHYON_LDAP_STARTTLS", _("StartTLS (with ldap://)"), "bool"),
            Item(
                "TACHYON_LDAP_CA_PEM",
                _("CA certificate (PEM)"),
                "pem",
                _("Only needed if the internal CA is not known to the system"),
            ),
            Item("TACHYON_LDAP_BIND_DN", _("Service account (bind DN)")),
            Item("TACHYON_LDAP_BIND_PASSWORD", _("Service account password"), "secret"),
            Item("TACHYON_LDAP_USER_BASE", _("User search base"), placeholder="OU=Users,DC=example,DC=local"),
            Item("TACHYON_LDAP_USER_FILTER", _("Filter"), help=_("Empty: default for the kind, needs {username}")),
            Item("TACHYON_LDAP_USERNAME_ATTR", _("Username attribute")),
            Item("TACHYON_LDAP_ID_ATTR", _("Attribute for the permanent ID")),
            Item("TACHYON_LDAP_REQUIRED_GROUP", _("Only members of this group (DN)")),
        ],
    ),
    (
        "jobs",
        _("Jobs"),
        _("Limits for jobs and ad hoc commands."),
        [
            Item("TACHYON_ADHOC_MODULES", _("Allowed ad hoc modules"), "list", _("Comma-separated")),
            Item(
                "TACHYON_RUN_CPU_LIMIT",
                _("CPU per job pod"),
                help=_("Kubernetes notation, e.g. 1 or 500m"),
                placeholder="1",
            ),
            Item(
                "TACHYON_RUN_MEMORY_LIMIT",
                _("Memory per job pod"),
                help=_("Kubernetes notation, e.g. 1Gi"),
                placeholder="1Gi",
            ),
            Item(
                "TACHYON_REQUIREMENTS_CACHE_HOURS",
                _("Cache for requirements.yml (hours)"),
                "int",
                _("Reuse installed collections and roles for this long. 0: install again for every job"),
                placeholder="24",
            ),
            Item(
                "TACHYON_OUTPUT_KEEP_DAYS",
                _("Delete job output after (days)"),
                "int",
                _("0: never delete"),
                placeholder="0",
            ),
            Item(
                "TACHYON_JOB_KEEP_DAYS",
                _("Delete jobs after (days)"),
                "int",
                _("0: never delete"),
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
                _("Daily backup"),
                "bool",
                _("Automatically once a day. In Kubernetes, the Helm chart’s CronJob starts it"),
            ),
            Item(
                "TACHYON_BACKUP_TIME",
                _("Backup time"),
                "time",
                _("Tachyon’s time zone. The backup starts at most 15 minutes later"),
                placeholder="02:17",
            ),
            Item(
                "TACHYON_BACKUP_KEEP",
                _("Newest backups to keep"),
                "int",
                _("At most this many backups stay on this server (1 to 10), Tachyon deletes older ones"),
                placeholder="10",
            ),
        ],
    ),
    (
        "monitoring",
        _("Monitoring"),
        _("Prometheus reads the metrics at /metrics with this token. Empty: endpoint off."),
        [
            Item(
                "TACHYON_METRICS_TOKEN",
                _("Token for /metrics"),
                "secret",
                _("At least 32 characters, e.g. from “openssl rand -hex 32”"),
            ),
        ],
    ),
    (
        "targets",
        _("Allowed targets"),
        _("Protects against requests into the internal network."),
        [
            Item("TACHYON_GIT_ALLOWED_HOSTS", _("Git servers"), "list", _("Comma-separated, empty = all")),
            Item(
                "TACHYON_NOTIFY_ALLOWED_HOSTS",
                _("Allowed targets for webhook notifications"),
                "list",
                _("Domains, comma-separated"),
            ),
        ],
    ),
]

ITEMS = {i.key: i for _g, _l, _d, items in GROUPS for i in items}
SECRET_KEYS = {k for k, i in ITEMS.items() if i.kind == "secret"}


# Explanation behind the info symbol: what belongs in the field, with an example
TIPS = {
    "TACHYON_SMTP_HOST": _(
        "Name or IP of the mail server Tachyon sends e-mail through, e.g. smtp.office365.com or the internal "
        "relay server"
    ),
    "TACHYON_SMTP_PORT": _(
        "Port of the mail server. Usual: 587 with STARTTLS, 465 with SSL, 25 for an internal relay without sign-in"
    ),
    "TACHYON_SMTP_SECURITY": _(
        "starttls: the connection is encrypted after it starts (port 587). ssl: encrypted from the start (port "
        "465). none: unencrypted, only allowed with localhost"
    ),
    "TACHYON_SMTP_USER": _(
        "Account for signing in to the mail server, often the sender address. Empty if the server needs no sign-in"
    ),
    "TACHYON_SMTP_PASSWORD": _("Password of the mail account. Stored encrypted and never shown again"),
    "TACHYON_SMTP_FROM": _("Address shown as sender in the e-mails. The mail server must allow this address"),
    "TACHYON_OIDC_NAME": _("Text on the button of the sign-in page, e.g. “Microsoft” or “Company account”"),
    "TACHYON_OIDC_ISSUER": _(
        "Address of the sign-in service. Entra ID: https://login.microsoftonline.com/<tenant ID>/v2.0, Keycloak: "
        "https://<server>/realms/<realm>, GitLab: https://<gitlab server>"
    ),
    "TACHYON_OIDC_METADATA_URL": _("Only fill in if the metadata is not at <issuer>/.well-known/openid-configuration"),
    "TACHYON_OIDC_CLIENT_ID": _(
        "ID of the app registration at the sign-in service (Entra ID: “Application (client) ID”)"
    ),
    "TACHYON_OIDC_CLIENT_SECRET": _(
        "Secret key of the app registration. Enter <Tachyon address>/login/oidc/callback there as the redirect URL"
    ),
    "TACHYON_OIDC_SCOPES": _("Which details Tachyon requests. “openid email profile” is usually enough"),
    "TACHYON_OIDC_USERNAME_CLAIM": _(
        "Field in the token that becomes the username in Tachyon. Empty: preferred_username (Entra ID: UPN)"
    ),
    "TACHYON_OIDC_GROUPS_CLAIM": _(
        "Field in the token with the person’s groups. Tachyon uses it to assign them to teams automatically. "
        "Empty: groups"
    ),
    "TACHYON_OIDC_ALLOWED_DOMAINS": _(
        "Only accounts of these domains may sign in, e.g. “example.com”. Separate several with commas"
    ),
    "TACHYON_OIDC_CREATE_USERS": _(
        "Yes: anyone signing in for the first time gets an account automatically (without projects). No: only "
        "people who have signed in this way before can sign in"
    ),
    "TACHYON_LDAP_NAME": _("Text on the sign-in page, e.g. “Active Directory” or “Company account”"),
    "TACHYON_LDAP_TYPE": _(
        "ad: Microsoft Active Directory (username sAMAccountName, nested groups). generic: OpenLDAP, 389 DS, "
        "FreeIPA (username uid)"
    ),
    "TACHYON_LDAP_URL": _(
        "Address of the domain controller. Recommended: ldaps://dc01.example.local (port 636, encrypted)"
    ),
    "TACHYON_LDAP_STARTTLS": _(
        "Only with an ldap:// address (port 389): Yes encrypts the connection after it starts. Not needed with ldaps://"
    ),
    "TACHYON_LDAP_CA_PEM": _(
        "Certificate of the internal certificate authority in PEM format (starts with -----BEGIN "
        "CERTIFICATE-----). Without a matching certificate Tachyon refuses the connection"
    ),
    "TACHYON_LDAP_BIND_DN": _(
        "Service account Tachyon uses to search for users, e.g. CN=svc-tachyon,OU=Service "
        "accounts,DC=example,DC=local. Read rights are enough"
    ),
    "TACHYON_LDAP_BIND_PASSWORD": _("Password of the service account. Stored encrypted and never shown again"),
    "TACHYON_LDAP_USER_BASE": _(
        "Tachyon searches for users from this OU (including sub-OUs), e.g. OU=Users,DC=example,DC=local"
    ),
    "TACHYON_LDAP_USER_FILTER": _(
        "Leaving it empty usually works. AD default: (&(objectClass=user)(sAMAccountName={username})). "
        "{username} is the name entered"
    ),
    "TACHYON_LDAP_USERNAME_ATTR": _("Leaving it empty usually works. Default: sAMAccountName (AD) or uid (generic)"),
    "TACHYON_LDAP_ID_ATTR": _(
        "Fixed ID that does not change when an account is renamed. Leave empty: objectGUID (AD) or entryUUID (generic)"
    ),
    "TACHYON_LDAP_REQUIRED_GROUP": _(
        "Only members of this group may sign in (also nested in AD), e.g. "
        "CN=Tachyon-Users,OU=Groups,DC=example,DC=local. Empty: all users of the search base"
    ),
    "TACHYON_ADHOC_MODULES": _(
        "Ansible modules allowed in ad hoc commands, e.g. ping, setup, service, shell. Empty: safe default list"
    ),
    "TACHYON_RUN_CPU_LIMIT": _("The most CPU a job may use. 1 = one core, 500m = half a core"),
    "TACHYON_RUN_MEMORY_LIMIT": _(
        "The most memory a job may use, e.g. 512Mi or 2Gi. If it is too little, Kubernetes stops the job"
    ),
    "TACHYON_REQUIREMENTS_CACHE_HOURS": _(
        "Collections and roles from requirements.yml are reused for this long instead of being downloaded for "
        "every job. 0 turns the cache off"
    ),
    "TACHYON_OUTPUT_KEEP_DAYS": _(
        "Deletes the output of older jobs every night. The job itself stays with status, duration and result per "
        "host. Deleted output can only be recovered from a backup"
    ),
    "TACHYON_JOB_KEEP_DAYS": _(
        "Deletes older jobs completely every night, also from the host history and the overview. The latest "
        "check mode and Apply job of each template and the audit log are kept"
    ),
    "TACHYON_BEAT_BACKUP": _(
        "Yes: Tachyon creates an encrypted backup of the database once a day. No: manual backups only"
    ),
    "TACHYON_BACKUP_TIME": _("Time for the daily backup, ideally at night when no jobs are running"),
    "TACHYON_BACKUP_KEEP": _("This many backups are kept (1 to 10). At the next backup the oldest one is deleted"),
    "TACHYON_METRICS_TOKEN": _("Prometheus sends this token as “Authorization: Bearer …”. Empty: /metrics is off"),
    "TACHYON_GIT_ALLOWED_HOSTS": _(
        "Repositories may only be cloned from these servers, e.g. gitlab.example.com, github.com. Empty: all"
    ),
    "TACHYON_NOTIFY_ALLOWED_HOSTS": _(
        "Tachyon may only send notifications to these domains (Teams, Slack, webhooks). Protects against sending "
        "data to foreign servers"
    ),
}
