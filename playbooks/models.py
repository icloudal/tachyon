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

# Task file, handler or similar of a role: not a playbook but a case for "Run role"
_ROLE_FILE = re.compile(
    r"(?:^|/)roles/(?P<role>[^/]+(?:/[^/]+){0,3}?)/(?:tasks|handlers|vars|defaults|meta)/(?P<file>.+?)(?:\.ya?ml)?$"
)
_PATTERN = re.compile(r"^(?!-)[A-Za-z0-9_.*:!&,\[\]-]{1,500}$")
_TAGS = re.compile(r"^(?!-)[A-Za-z0-9_.,-]{1,500}$")


def validate_playbook_path(path: str) -> None:
    validate_repo_path(path)
    if not path.endswith((".yml", ".yaml")):
        raise ValidationError(_("A playbook ends in .yml or .yaml"))
    if m := _ROLE_FILE.search(path):
        raise ValidationError(
            _(
                "%(path)s belongs to the role “%(role)s” and is not a playbook (it lacks “- hosts: …”). Choose "
                "“Run a role” with role %(role_path)s and task file %(file)s"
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
    """roles/<r>/tasks/<file>.yml -> (path to the role, task file) for "Run role", else None"""
    m = _ROLE_TASKS_FILE.fullmatch(path or "")
    if not m or not ROLE_PATH.fullmatch(m.group("role_path")) or not ROLE_TASKS.fullmatch(m.group("file")):
        return None
    return m.group("role_path"), m.group("file")


def validate_role_path(path: str) -> None:
    if not ROLE_PATH.fullmatch(path or "") or ".." in path.split("/"):
        raise ValidationError(_("Path to the role in the repository, e.g. roles/firewall or ansible/roles/firewall"))


def validate_role_tasks(value: str) -> None:
    if value and not ROLE_TASKS.fullmatch(value):
        raise ValidationError(_("Name of the task file without .yml, e.g. audit or main"))


def validate_limit(value: str) -> None:
    if value and not _PATTERN.match(value):
        raise ValidationError(_("Allowed are host and group names, the wildcard * and the characters : ! & ,"))


def validate_tags(value: str) -> None:
    if value and not _TAGS.match(value):
        raise ValidationError(_("Separate tags with commas, without spaces"))


_LABEL = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,29}$")


def normalize_labels(value: str) -> str:
    """Labels in lower case, without spaces and duplicates, separated by ", " """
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
        raise ValidationError(_("Up to 10 labels, separated by commas: letters, digits, - _ . (max. 30 characters)"))


def parse_extra_vars(text: str) -> dict:
    if not (text or "").strip():
        return {}
    try:
        data = safeyaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValidationError(_("Invalid YAML: %(error)s") % {"error": exc}) from exc
    if not isinstance(data, dict):
        raise ValidationError(_("Extra variables must be a YAML mapping, e.g. “version: 2”"))
    return data


# Last part of a key name that points to a secret (db_password, api_token, client_secret …)
_SECRET_LAST = {"pass", "password", "passwd", "pwd", "passphrase", "secret", "token", "apikey", "pin"}
# "key" only together with these predecessors (api_key, private_key, aws_secret_access_key …)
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
    """Paths of keys that are named like secrets and have a plain text value (Jinja references are allowed)"""
    return list(_secret_paths(data))


# Connection variables that could switch off the host key check (known_hosts)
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
    """Variables that would bypass the host key check. ProxyJump and other SSH options stay allowed"""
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
        "%(names)s is not allowed: Tachyon always checks host keys against known_hosts. Add the host key to the "
        "inventory under known_hosts"
    ) % {"names": ", ".join(names)}


def check_vars(data: dict) -> None:
    """Same rules for variables from template, environment and start form"""
    if bad := connection_var_problems(data):
        raise ValidationError(connection_error(bad))
    found = plaintext_secrets(data)
    if found:
        raise ValidationError(
            _(
                "extra_vars contains plaintext secrets (%(names)s). Store them as a credential or encrypted with "
                "ansible-vault and reference them with Jinja, e.g. “{{ vault_db_password }}”"
            )
            % {"names": ", ".join(found)}
        )


def validate_extra_vars(text: str) -> None:
    check_vars(parse_extra_vars(text))


class Template(models.Model):
    class Kind(models.TextChoices):
        PLAYBOOK = "playbook", _("Run a playbook")
        ROLE = "role", _("Run a role")

    class Platform(models.TextChoices):
        """Target system: only decides which sign-in the form offers"""

        LINUX = "linux", "Linux"
        WINDOWS = "windows", "Windows"
        MACOS = "macos", "macOS"
        NETWORK = "network", _("Network devices")
        MIXED = "", _("Other or mixed")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="templates")
    name = models.CharField(_("Name"), max_length=100)
    description = models.TextField(_("Description"), blank=True)
    repository = models.ForeignKey(Repository, on_delete=models.PROTECT, related_name="+", verbose_name=_("Repository"))
    kind = models.CharField(_("Type"), max_length=10, choices=Kind.choices, default=Kind.PLAYBOOK)
    playbook = models.CharField(_("Playbook"), max_length=300, blank=True, validators=[validate_playbook_path])
    role_path = models.CharField(_("Role"), max_length=300, blank=True, validators=[validate_role_path])
    role_tasks = models.CharField(
        _("Task file of the role"), max_length=100, blank=True, validators=[validate_role_tasks]
    )
    platform = models.CharField(
        _("Target system"), max_length=10, choices=Platform.choices, blank=True, default=Platform.MIXED
    )
    inventory = models.ForeignKey(Inventory, on_delete=models.PROTECT, related_name="+", verbose_name=_("Inventory"))
    ssh_credential = models.ForeignKey(
        Credential,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("SSH key for the hosts"),
    )
    extra_ssh_credentials = models.ManyToManyField(
        "credentials.Credential",
        blank=True,
        related_name="+",
        verbose_name=_("More SSH keys"),
        help_text=_(
            "For hosts with a different key, at most 4. SSH tries all keys in turn. The user of these "
            "credentials is not used: for different users set ansible_user in the inventory"
        ),
    )
    vault_credential = models.ForeignKey(
        Credential, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("Vault password")
    )
    become_credential = models.ForeignKey(
        Credential, null=True, blank=True, on_delete=models.PROTECT, related_name="+", verbose_name=_("become password")
    )
    galaxy_credential = models.ForeignKey(
        Credential,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("Galaxy / Automation Hub"),
        help_text=_("Token for requirements.yml from Automation Hub or your own Galaxy server"),
    )
    extra_credentials = models.ManyToManyField(
        "credentials.Credential",
        blank=True,
        related_name="+",
        verbose_name=_("Other credentials"),
        help_text=_("Credentials of custom types, e.g. for an API; their values reach the job as variables"),
    )

    labels = models.CharField(
        _("Labels"),
        max_length=330,
        blank=True,
        validators=[validate_labels],
        help_text=_("For filtering the list, separated by commas, e.g. linux, maintenance"),
    )
    environment = models.ForeignKey(
        "environments.Environment",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="templates",
        verbose_name=_("Environment"),
    )
    extra_vars = models.TextField(_("Extra variables (YAML)"), blank=True, validators=[validate_extra_vars])
    limit = models.CharField(_("Limit"), max_length=500, blank=True, validators=[validate_limit])
    tags = models.CharField(_("Tags"), max_length=500, blank=True, validators=[validate_tags])
    skip_tags = models.CharField(_("Skip tags"), max_length=500, blank=True, validators=[validate_tags])
    become = models.BooleanField(_("become (sudo)"), default=False, help_text=_("Run tasks with elevated privileges"))
    become_user = models.CharField(
        _("become user"), max_length=64, blank=True, validators=[validate_remote_user], help_text=_("Empty: root")
    )
    forks = models.PositiveSmallIntegerField(
        _("Forks"),
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text=_("Hosts in parallel"),
    )
    verbosity = models.PositiveSmallIntegerField(
        _("Verbosity"), default=0, choices=[(0, "normal"), (1, "-v"), (2, "-vv"), (3, "-vvv"), (4, "-vvvv")]
    )
    diff = models.BooleanField(_("Diff"), default=False, help_text=_("Show changes to files in the job output"))
    timeout_seconds = models.PositiveIntegerField(_("Time limit in seconds"), default=3600)
    install_requirements = models.BooleanField(
        _("Install dependencies"),
        default=True,
        help_text=_(
            "Install collections/requirements.yml, roles/requirements.yml and requirements.yml from the "
            "repository with ansible-galaxy before the playbook"
        ),
    )
    # Provisioning callback: a new host starts the template itself; only the hash of the key is stored
    callback_uid = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    callback_key_hash = models.CharField(max_length=64, blank=True, editable=False)
    require_check_hours = models.PositiveIntegerField(
        _("Apply only after check mode (hours)"),
        default=0,
        validators=[MaxValueValidator(24 * 30)],
        help_text=_(
            "Apply only if a check mode run finished without failures after the last change to the template and "
            "within this time. 0: off"
        ),
    )
    allow_concurrent = models.BooleanField(
        _("Allow concurrent jobs"),
        default=True,
        help_text=_("Off: a new job waits until the running job of this template has finished"),
    )
    store_facts = models.BooleanField(
        _("Store facts"),
        default=False,
        help_text=_("Store the gathered facts (gather_facts) per host and show them in the hosts view"),
    )
    # Ask at start ("Prompt on launch") and survey questions (YAML, see playbooks/survey.py)
    ask_limit = models.BooleanField(_("Ask for limit at launch"), default=False)
    ask_tags = models.BooleanField(_("Ask for tags at launch"), default=False)
    ask_inventory = models.BooleanField(_("Ask for inventory at launch"), default=False)
    ask_variables = models.BooleanField(
        _("Prompt for variables on launch"),
        default=False,
        help_text=_("Enter extra variables (YAML) on launch; they override those of the template"),
    )
    ask_options = models.BooleanField(
        _("Prompt for execution options on launch"),
        default=False,
        help_text=_("Change verbosity, forks, diff, become and time limit per job"),
    )
    ask_environment = models.BooleanField(_("Prompt for environment on launch"), default=False)
    survey_spec = models.TextField(
        _("Survey (YAML)"),
        blank=True,
        help_text=_(
            "Questions at launch, each with var, label, type (text, textarea, integer, float, choice, "
            "multichoice, password, boolean), required, default, choices. Answers become variables"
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
        """What is run, for lists and jobs"""
        if self.kind == self.Kind.ROLE:
            return _("Role %(role)s: %(tasks)s") % {"role": self.role_name, "tasks": self.role_tasks or "main"}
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
        """Successful check mode run that releases Apply; None if none is valid. It must have started after the last
        change of the template. With fingerprint only a check with the same start values (inventory, environment,
        limit, tags, variables, options)"""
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
        """Start through the form instead of directly"""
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
