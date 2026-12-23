import re

import yaml
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential, validate_remote_user
from inventories.models import Inventory, validate_repo_path
from projects.models import Project
from repos.models import Repository
from runner.job import ROLE_PATH, ROLE_TASKS
from tachyon import safeyaml

# Task-Datei, Handler o. Ä. einer Rolle: kein Playbook, sondern ein Fall für «Rolle ausführen»
_ROLE_FILE = re.compile(
    r"(?:^|/)roles/(?P<role>[^/]+(?:/[^/]+){0,3}?)/(?:tasks|handlers|vars|defaults|meta)/(?P<file>.+?)(?:\.ya?ml)?$"
)
_PATTERN = re.compile(r"^(?!-)[A-Za-z0-9_.*:!&,\[\]-]{1,500}$")
_TAGS = re.compile(r"^(?!-)[A-Za-z0-9_.,-]{1,500}$")


def validate_playbook_path(path: str) -> None:
    validate_repo_path(path)
    if not path.endswith((".yml", ".yaml")):
        raise ValidationError(_("Ein Playbook endet auf .yml oder .yaml"))
    if m := _ROLE_FILE.search(path):
        raise ValidationError(
            _(
                "%(path)s gehört zur Rolle «%(role)s» und ist kein Playbook (es fehlt «- hosts: …»). "
                "Wähle «Rolle ausführen» mit Rolle %(role_path)s und Task-Datei %(file)s"
            )
            % {
                "path": path,
                "role": m.group("role"),
                "role_path": path[: m.start("role")] + m.group("role"),
                "file": m.group("file"),
            }
        )


_ROLE_TASKS_FILE = re.compile(r"^(?P<role_path>(?:[^/]+/)*roles/[^/]+(?:/[^/]+){0,3}?)/tasks/(?P<file>[^/]+?)\.ya?ml$")


def as_role(path: str):
    """roles/<r>/tasks/<datei>.yml -> (Pfad zur Rolle, Task-Datei) für «Rolle ausführen», sonst None"""
    m = _ROLE_TASKS_FILE.fullmatch(path or "")
    if not m or not ROLE_PATH.fullmatch(m.group("role_path")) or not ROLE_TASKS.fullmatch(m.group("file")):
        return None
    return m.group("role_path"), m.group("file")


def validate_role_path(path: str) -> None:
    if not ROLE_PATH.fullmatch(path or "") or ".." in path.split("/"):
        raise ValidationError(_("Pfad zur Rolle im Repository, z. B. roles/firewall oder ansible/roles/firewall"))


def validate_role_tasks(value: str) -> None:
    if value and not ROLE_TASKS.fullmatch(value):
        raise ValidationError(_("Name der Task-Datei ohne .yml, z. B. audit oder main"))


def validate_limit(value: str) -> None:
    if value and not _PATTERN.match(value):
        raise ValidationError(_("Erlaubt sind Host- und Gruppennamen, Platzhalter * und die Zeichen : ! & ,"))


def validate_tags(value: str) -> None:
    if value and not _TAGS.match(value):
        raise ValidationError(_("Tags durch Komma trennen, ohne Leerzeichen"))


_LABEL = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,29}$")


def normalize_labels(value: str) -> str:
    """Labels klein, ohne Leerzeichen und doppelte, durch «, » getrennt"""
    seen = []
    for part in (value or "").split(","):
        label = part.strip().lower()
        if label and label not in seen:
            seen.append(label)
    return ", ".join(seen)


def label_list(value: str) -> list[str]:
    return [x for x in normalize_labels(value).split(", ") if x]


def validate_labels(value: str) -> None:
    labels = label_list(value)
    if len(labels) > 10 or not all(_LABEL.match(x) for x in labels):
        raise ValidationError(_("Bis 10 Labels, durch Komma getrennt: Buchstaben, Ziffern, - _ . (max. 30 Zeichen)"))


def parse_extra_vars(text: str) -> dict:
    if not (text or "").strip():
        return {}
    try:
        data = safeyaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValidationError(_("YAML ungültig: %(error)s") % {"error": exc}) from exc
    if not isinstance(data, dict):
        raise ValidationError(_("Zusätzliche Variablen müssen eine YAML-Zuordnung sein, z. B. «version: 2»"))
    return data


# Letztes Namensteil eines Schlüssels, das auf ein Secret hinweist (db_password, api_token, client_secret …)
_SECRET_LAST = {"pass", "password", "passwd", "pwd", "passphrase", "secret", "token", "apikey", "pin"}
# «key» nur zusammen mit diesen Vorgängern (api_key, private_key, aws_secret_access_key …)
_SECRET_KEY_PREV = {"api", "private", "access", "secret", "ssh", "encryption", "signing", "master"}


def _is_secret_key(key) -> bool:
    parts = [p for p in re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key)).lower()) if p]
    if not parts:
        return False
    if parts[-1] in _SECRET_LAST:
        return True
    return parts[-1] == "key" and len(parts) > 1 and parts[-2] in _SECRET_KEY_PREV


def _secret_paths(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            sub = f"{path}.{k}" if path else str(k)
            if isinstance(v, str) and v.strip() and not v.strip().startswith("{{") and _is_secret_key(k):
                yield sub
            else:
                yield from _secret_paths(v, sub)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _secret_paths(v, f"{path}[{i}]")


def plaintext_secrets(data) -> list[str]:
    """Pfade der Schlüssel, die wie Secrets heißen und einen Klartext-Wert haben (Jinja-Verweise sind erlaubt)"""
    return list(_secret_paths(data))


# Verbindungs-Variablen, mit denen sich die Host-Key-Prüfung (known_hosts) abschalten liesse
HOST_KEY_VARS = {
    "ansible_host_key_checking",
    "ansible_ssh_host_key_checking",
    "ansible_paramiko_host_key_checking",
    "ansible_ssh_executable",
}
SSH_ARG_VARS = {
    "ansible_ssh_args",
    "ansible_ssh_common_args",
    "ansible_ssh_extra_args",
    "ansible_scp_extra_args",
    "ansible_sftp_extra_args",
}
_SSH_HOST_KEY_OPTION = re.compile(
    r"stricthostkeychecking|userknownhostsfile|globalknownhostsfile|knownhostscommand", re.IGNORECASE
)


def connection_var_problems(data) -> list[str]:
    """Variablen, die die Host-Key-Prüfung aushebeln würden. ProxyJump und andere SSH-Optionen bleiben erlaubt"""
    if not isinstance(data, dict):
        return []
    found = []
    for key, value in data.items():
        name = str(key).lower()
        jinja = "{{" in str(value) or "{%" in str(value)
        if name in HOST_KEY_VARS or (name in SSH_ARG_VARS and (jinja or _SSH_HOST_KEY_OPTION.search(str(value)))):
            found.append(str(key))
    return found


def connection_error(names: list[str]) -> str:
    return _(
        "%(names)s ist nicht erlaubt: Tachyon prüft Host-Keys immer gegen known_hosts. "
        "Trage den Host-Key im Inventory unter known_hosts ein"
    ) % {"names": ", ".join(names)}


def check_vars(data: dict) -> None:
    """Gleiche Regeln für Variablen aus Template, Environment und Start-Formular"""
    if bad := connection_var_problems(data):
        raise ValidationError(connection_error(bad))
    found = plaintext_secrets(data)
    if found:
        raise ValidationError(
            _(
                "extra_vars enthält Secrets im Klartext (%(names)s). Lege sie als Credential oder "
                "verschlüsselt mit ansible-vault ab und referenziere sie per Jinja, z. B. «{{ vault_db_password }}»"
            )
            % {"names": ", ".join(found)}
        )


def validate_extra_vars(text: str) -> None:
    check_vars(parse_extra_vars(text))


class Template(models.Model):
    class Kind(models.TextChoices):
        PLAYBOOK = "playbook", _("Playbook ausführen")
        ROLE = "role", _("Rolle ausführen")

    class Platform(models.TextChoices):
        """Zielsystem: bestimmt nur, welche Anmeldung das Formular anbietet"""

        LINUX = "linux", "Linux"
        WINDOWS = "windows", "Windows"
        MACOS = "macos", "macOS"
        NETWORK = "network", _("Netzwerkgeräte")
        MIXED = "", _("Andere oder gemischt")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="templates")
    name = models.CharField(_("Name"), max_length=100)
    description = models.TextField(_("Beschreibung"), blank=True)
    repository = models.ForeignKey(Repository, on_delete=models.PROTECT, related_name="+", verbose_name=_("Repository"))
    kind = models.CharField(_("Art"), max_length=10, choices=Kind.choices, default=Kind.PLAYBOOK)
    playbook = models.CharField(_("Playbook"), max_length=300, blank=True, validators=[validate_playbook_path])
    role_path = models.CharField(_("Rolle"), max_length=300, blank=True, validators=[validate_role_path])
    role_tasks = models.CharField(
        _("Task-Datei der Rolle"), max_length=100, blank=True, validators=[validate_role_tasks]
    )
    platform = models.CharField(
        _("Zielsystem"), max_length=10, choices=Platform.choices, blank=True, default=Platform.MIXED
    )
    inventory = models.ForeignKey(Inventory, on_delete=models.PROTECT, related_name="+", verbose_name=_("Inventory"))
    ssh_credential = models.ForeignKey(
        Credential,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("SSH-Key für die Hosts"),
    )
    extra_ssh_credentials = models.ManyToManyField(
        "credentials.Credential",
        blank=True,
        related_name="+",
        verbose_name=_("Weitere SSH-Keys"),
        help_text=_(
            "Für Hosts mit anderem Schlüssel, höchstens 4. SSH probiert alle Schlüssel der Reihe nach. "
            "Der Benutzer dieser Credentials zählt nicht: bei verschiedenen Benutzern ansible_user im Inventory setzen"
        ),
    )
    vault_credential = models.ForeignKey(
        Credential, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("Vault-Passwort")
    )
    become_credential = models.ForeignKey(
        Credential, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("become-Passwort")
    )
    galaxy_credential = models.ForeignKey(
        Credential,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("Galaxy / Automation Hub"),
        help_text=_("Token für requirements.yml aus Automation Hub oder einem eigenen Galaxy-Server"),
    )
    extra_credentials = models.ManyToManyField(
        "credentials.Credential",
        blank=True,
        related_name="+",
        verbose_name=_("Weitere Credentials"),
        help_text=_("Credentials eigener Typen, z. B. für eine API; ihre Werte kommen als Variablen in den Job"),
    )

    labels = models.CharField(
        _("Labels"),
        max_length=330,
        blank=True,
        validators=[validate_labels],
        help_text=_("Zum Filtern in der Liste, durch Komma getrennt, z. B. linux, wartung"),
    )
    environment = models.ForeignKey(
        "environments.Environment",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="templates",
        verbose_name=_("Environment"),
    )
    extra_vars = models.TextField(_("Zusätzliche Variablen (YAML)"), blank=True, validators=[validate_extra_vars])
    limit = models.CharField(_("Limit"), max_length=500, blank=True, validators=[validate_limit])
    tags = models.CharField(_("Tags"), max_length=500, blank=True, validators=[validate_tags])
    skip_tags = models.CharField(_("Skip-Tags"), max_length=500, blank=True, validators=[validate_tags])
    become = models.BooleanField(_("become (sudo)"), default=False, help_text=_("Tasks mit erhöhten Rechten ausführen"))
    become_user = models.CharField(
        _("become-Benutzer"), max_length=64, blank=True, validators=[validate_remote_user], help_text=_("Leer: root")
    )
    forks = models.PositiveSmallIntegerField(
        _("Forks"), default=5, validators=[MinValueValidator(1), MaxValueValidator(100)], help_text=_("Hosts parallel")
    )
    verbosity = models.PositiveSmallIntegerField(
        _("Verbosity"), default=0, choices=[(0, "normal"), (1, "-v"), (2, "-vv"), (3, "-vvv"), (4, "-vvvv")]
    )
    diff = models.BooleanField(_("Diff"), default=False, help_text=_("Änderungen an Dateien im Job-Output zeigen"))
    timeout_seconds = models.PositiveIntegerField(_("Zeitlimit in Sekunden"), default=3600)
    install_requirements = models.BooleanField(
        _("Abhängigkeiten installieren"),
        default=True,
        help_text=_(
            "Vor dem Playbook collections/requirements.yml, roles/requirements.yml und requirements.yml aus dem "
            "Repository mit ansible-galaxy installieren"
        ),
    )
    # Provisioning-Callback: neuer Host startet das Template selbst; nur der Hash des Schlüssels wird gespeichert
    callback_uid = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    callback_key_hash = models.CharField(max_length=64, blank=True, editable=False)
    require_check_hours = models.PositiveIntegerField(
        _("Apply erst nach Check-Mode (Stunden)"),
        default=0,
        validators=[MaxValueValidator(24 * 30)],
        help_text=_(
            "Apply nur, wenn ein Check-Mode-Lauf seit der letzten Änderung am Template und innerhalb dieser Zeit "
            "ohne Fehler durchlief. 0: aus"
        ),
    )
    allow_concurrent = models.BooleanField(
        _("Gleichzeitige Jobs erlauben"),
        default=True,
        help_text=_("Aus: ein neuer Job wartet, bis der laufende Job dieses Templates fertig ist"),
    )
    store_facts = models.BooleanField(
        _("Facts speichern"),
        default=False,
        help_text=_("Gesammelte Facts (gather_facts) pro Host speichern und in der Hosts-Ansicht zeigen"),
    )
    # Beim Start abfragen («Prompt on launch») und Survey-Fragen (YAML, siehe playbooks/survey.py)
    ask_limit = models.BooleanField(_("Limit beim Start abfragen"), default=False)
    ask_tags = models.BooleanField(_("Tags beim Start abfragen"), default=False)
    ask_inventory = models.BooleanField(_("Inventory beim Start abfragen"), default=False)
    ask_variables = models.BooleanField(
        _("Variablen beim Start abfragen"),
        default=False,
        help_text=_("Zusätzliche Variablen (YAML) beim Start eingeben, sie überschreiben die des Templates"),
    )
    ask_options = models.BooleanField(
        _("Ausführungsoptionen beim Start abfragen"),
        default=False,
        help_text=_("Verbosity, Forks, Diff, become und Zeitlimit pro Job ändern"),
    )
    ask_environment = models.BooleanField(_("Environment beim Start abfragen"), default=False)
    survey_spec = models.TextField(
        _("Survey (YAML)"),
        blank=True,
        help_text=_(
            "Fragen beim Start, je mit var, label, type (text, textarea, integer, float, choice, multichoice, "
            "password, boolean), required, default, choices. Antworten werden zu Variablen"
        ),
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_template_name")]

    def __str__(self) -> str:
        return self.name

    @property
    def role_name(self) -> str:
        m = ROLE_PATH.fullmatch(self.role_path)
        return m.group("name") if m else self.role_path.rsplit("/", 1)[-1]

    @property
    def target_label(self) -> str:
        """Was ausgeführt wird, für Listen und Jobs"""
        if self.kind == self.Kind.ROLE:
            return _("Rolle %(role)s: %(tasks)s") % {"role": self.role_name, "tasks": self.role_tasks or "main"}
        return self.playbook

    def extra_vars_dict(self) -> dict:
        return parse_extra_vars(self.extra_vars)

    def survey(self) -> list[dict]:
        from playbooks.survey import parse_survey

        return parse_survey(self.survey_spec)

    def new_callback_key(self) -> str:
        import hashlib
        import secrets
        import uuid

        raw = secrets.token_urlsafe(32)
        self.callback_uid = self.callback_uid or uuid.uuid4()
        self.callback_key_hash = hashlib.sha256(raw.encode()).hexdigest()
        return raw

    def check_callback_key(self, raw: str) -> bool:
        import hashlib
        import hmac

        if not raw or not self.callback_key_hash:
            return False
        return hmac.compare_digest(hashlib.sha256(raw.encode()).hexdigest(), self.callback_key_hash)

    def last_good_check(self, fingerprint: str | None = None):
        """Erfolgreicher Check-Mode-Lauf, der Apply freigibt; None, wenn keiner gilt. Er muss nach der letzten
        Änderung am Template gestartet sein. Mit fingerprint nur ein Check mit denselben Startwerten
        (Inventory, Environment, Limit, Tags, Variablen, Optionen)"""
        from datetime import timedelta

        from django.utils import timezone

        if not self.require_check_hours:
            return None
        checks = self.runs.filter(
            mode="check",
            status="success",
            started_at__gte=self.updated_at,
            finished_at__gte=timezone.now() - timedelta(hours=self.require_check_hours),
        ).order_by("-finished_at")
        if fingerprint is None:
            return checks.first()
        return next((c for c in checks[:50] if c.fingerprint() == fingerprint), None)

    @property
    def apply_locked(self) -> bool:
        return bool(self.require_check_hours) and self.last_good_check() is None

    @property
    def needs_prompt(self) -> bool:
        """Start über das Formular statt direkt"""
        return bool(
            self.ask_limit
            or self.ask_tags
            or self.ask_inventory
            or self.ask_variables
            or self.ask_options
            or self.ask_environment
            or self.survey_spec.strip()
        )

    def clean(self):
        super().clean()
        from playbooks.survey import parse_survey

        try:
            parse_survey(self.survey_spec)
        except ValidationError as exc:
            raise ValidationError({"survey_spec": exc.messages}) from exc

    def label_list(self) -> list[str]:
        return label_list(self.labels)
