from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential, Kind, password_logins
from environments.models import Environment
from inventories.models import Inventory
from playbooks.models import Template
from repos.models import Repository


class TemplateForm(forms.ModelForm):
    class Meta:
        model = Template
        fields = [
            "name",
            "description",
            "labels",
            "repository",
            "kind",
            "playbook",
            "role_path",
            "role_tasks",
            "platform",
            "inventory",
            "ssh_credential",
            "extra_ssh_credentials",
            "vault_credential",
            "become_credential",
            "galaxy_credential",
            "extra_credentials",
            "become",
            "become_user",
            "limit",
            "tags",
            "skip_tags",
            "forks",
            "verbosity",
            "diff",
            "timeout_seconds",
            "environment",
            "extra_vars",
            "install_requirements",
            "store_facts",
            "allow_concurrent",
            "require_check_hours",
            "ask_inventory",
            "ask_limit",
            "ask_tags",
            "ask_variables",
            "ask_environment",
            "ask_options",
            "survey_spec",
        ]
        widgets = {
            "platform": forms.Select(attrs={"data-choice": ""}),
            "description": forms.Textarea(attrs={"rows": 2}),
            "extra_vars": forms.Textarea(attrs={"rows": 5, "spellcheck": "false", "data-yaml": "extra_vars"}),
            "survey_spec": forms.Textarea(
                attrs={
                    "rows": 7,
                    "spellcheck": "false",
                    "class": "mono",
                    "data-yaml": "survey",
                    "placeholder": (
                        "- var: stage\n  label: Stage\n  type: choice\n  choices: [test, prod]\n  required: true"
                    ),
                }
            ),
            "playbook": forms.TextInput(attrs={"data-suggest": "repo-playbooks", "spellcheck": "false"}),
            "role_path": forms.TextInput(attrs={"data-suggest": "role-paths", "spellcheck": "false"}),
            "role_tasks": forms.TextInput(
                attrs={"data-suggest": "role-tasks", "spellcheck": "false", "placeholder": "main"}
            ),
        }
        help_texts = {
            "kind": _("“Run a role” starts a task file of a role, without a playbook of its own in the repository"),
            "playbook": _("Path in the repository. The list shows the playbooks of the selected repository"),
            "role_path": _("Path to the role. The list shows the roles of the selected repository"),
            "role_tasks": _(
                "File from tasks/ without .yml, e.g. audit. Empty: main. The role's defaults and vars apply"
            ),
            "platform": _(
                "Decides which playbooks, sign-in and fields are shown. Linux covers all distributions. “Other "
                "or mixed” shows everything"
            ),
            "limit": _("Optional, e.g. web-0* or web:!web-03"),
            "tags": _("Optional, comma separated"),
            "skip_tags": _("Skip these tags, comma separated"),
            "forks": _("How many hosts at the same time (1 to 100, Ansible default 5)"),
            "verbosity": _("More details in the job output, e.g. for troubleshooting"),
            "timeout_seconds": _("The job is stopped after this time"),
            "environment": _("Variables and environment variables for all jobs of this template"),
            "extra_vars": _("If a name exists in both, the value here wins over the one from the environment"),
        }

    login_credential = forms.ModelChoiceField(
        Credential.objects.none(),
        label=_("Sign-in with user and password"),
        required=False,
        empty_label=_("None"),
        help_text=_("Credential of a type that sets ansible_password, e.g. “Windows (WinRM)”"),
    )
    # What does not fit a target system: hidden in the form (tachyon.js), emptied when saving
    NOT_FOR = {
        "linux": ("login_credential",),
        "macos": ("login_credential",),
        "windows": ("become_credential", "become_user", "become"),
        "network": (),
        "": (),
    }

    # Cards of the form: (key, title, help, fields). MAIN is on the left, SIDE on the right in the narrow column
    MAIN = (
        (
            "what",
            _("General"),
            "",
            ("platform", "name", "repository", "kind", "playbook", "role_path", "role_tasks"),
        ),
        (
            "where",
            _("Target and authentication"),
            "",
            (
                "inventory",
                "limit",
                "ssh_credential",
                "login_credential",
                "become_credential",
                "become_user",
                "vault_credential",
                "galaxy_credential",
                "extra_ssh_credentials",
                "extra_credentials",
            ),
        ),
        (
            "run",
            _("Tags and execution"),
            "",
            ("tags", "skip_tags", "forks", "timeout_seconds", "verbosity", "require_check_hours"),
        ),
        (
            "vars",
            _("Variables"),
            _("Environment first; the template's variables override those with the same name"),
            ("environment", "extra_vars"),
        ),
    )
    SIDE = (
        ("options", _("Options"), "", ("become", "diff", "install_requirements", "store_facts", "allow_concurrent")),
        (
            "prompts",
            _("Prompt on launch"),
            _("What is ticked here can be changed per job on launch"),
            (
                "ask_inventory",
                "ask_limit",
                "ask_tags",
                "ask_variables",
                "ask_environment",
                "ask_options",
                "survey_spec",
            ),
        ),
        ("info", _("Labels and description"), "", ("labels", "description")),
    )

    # Under the title "Ask at start" the short name is enough
    SHORT_LABELS = {
        "ask_inventory": _("Inventory"),
        "ask_limit": _("Limit"),
        "ask_tags": _("Tags"),
        "ask_variables": _("Variables"),
        "ask_environment": _("Environment"),
        "ask_options": _("Execution options"),
    }

    def _cards(self, spec) -> list:
        """[(key, title, help, fields)] without cards that have no field left"""
        cards = [(key, title, text, [self[n] for n in names if n in self.fields]) for key, title, text, names in spec]
        return [c for c in cards if c[3]]

    def main_cards(self) -> list:
        return self._cards(self.MAIN)

    def side_cards(self) -> list:
        return self._cards(self.SIDE)

    def clean_require_check_hours(self):
        return self.cleaned_data.get("require_check_hours") or 0

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        creds = Credential.objects.filter(project=project)
        self.fields["repository"].queryset = Repository.objects.filter(project=project)
        self.fields["inventory"].queryset = Inventory.objects.filter(project=project)
        self.fields["ssh_credential"].queryset = creds.filter(kind=Kind.SSH_KEY)
        ssh_keys = creds.filter(kind=Kind.SSH_KEY)
        self.fields["extra_ssh_credentials"].queryset = ssh_keys
        self.fields["extra_ssh_credentials"].widget = forms.CheckboxSelectMultiple()
        self.fields["extra_ssh_credentials"].widget.choices = self.fields["extra_ssh_credentials"].choices
        if ssh_keys.count() < 2 and not (self.instance.pk and self.instance.extra_ssh_credentials.exists()):
            del self.fields["extra_ssh_credentials"]
        self.fields["vault_credential"].queryset = creds.filter(kind=Kind.VAULT_PASSWORD)
        self.fields["become_credential"].queryset = creds.filter(kind=Kind.PASSWORD)
        self.fields["require_check_hours"].required = False
        self.fields["galaxy_credential"].queryset = creds.filter(kind=Kind.GALAXY)
        custom_creds = creds.filter(kind=Kind.CUSTOM)
        # Sign-ins with a password are listed under sign-in, not under "More credentials"
        logins = password_logins(project)
        self.fields["login_credential"].queryset = logins
        if self.instance.pk:
            self.initial["login_credential"] = self.instance.extra_credentials.filter(pk__in=logins).first()
        elif "platform" not in self.initial:
            self.initial["platform"] = Template.Platform.LINUX
        custom_creds = custom_creds.exclude(pk__in=logins)
        self.fields["extra_credentials"].queryset = custom_creds
        self.fields["extra_credentials"].widget = forms.CheckboxSelectMultiple()
        self.fields["extra_credentials"].widget.choices = self.fields["extra_credentials"].choices
        # Offer only what exists in the project: a choice with "None" as the only entry helps nobody
        if not custom_creds.exists():
            del self.fields["extra_credentials"]
        for f in ("vault_credential", "become_credential", "galaxy_credential"):
            if not self.fields[f].queryset.exists():
                del self.fields[f]
        # This choice stays: Windows does not work without a sign-in, and this way it is visible what is still
        # missing
        if not logins.exists():
            self.fields["login_credential"].empty_label = _("None in this project yet")
        self.fields["kind"].required = False
        self.fields["environment"].queryset = Environment.objects.filter(project=project)
        self.fields["environment"].empty_label = _("None")
        for f in ("ssh_credential", "vault_credential", "become_credential", "galaxy_credential"):
            if f in self.fields:
                self.fields[f].empty_label = _("None")
        self.fields["platform"].required = False
        self.fields["platform"].choices = Template.Platform.choices
        for platform, names in self.NOT_FOR.items():
            for f in names:
                if f in self.fields:
                    attrs = self.fields[f].widget.attrs
                    attrs["data-not-for"] = f"{attrs.get('data-not-for', '')} {platform}".strip()
        for f in ("repository", "inventory"):
            self.fields[f].empty_label = _("Please choose")
        for name, label in self.SHORT_LABELS.items():
            self.fields[name].label = label

    def clean_extra_ssh_credentials(self):
        from runner.job import MAX_EXTRA_SSH_KEYS

        chosen = self.cleaned_data["extra_ssh_credentials"]
        main = self.cleaned_data.get("ssh_credential")
        if chosen and main is None:
            raise ValidationError(_("Please choose the SSH key for the hosts first"))
        if main is not None:
            chosen = chosen.exclude(pk=main.pk)
        if chosen.count() > MAX_EXTRA_SSH_KEYS:
            raise ValidationError(
                _("At most %(n)s more SSH keys: servers disconnect after too many attempts") % {"n": MAX_EXTRA_SSH_KEYS}
            )
        return chosen

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Template.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name is already used in this project"))
        return name

    def clean(self):
        data = super().clean()
        data["kind"] = data.get("kind") or Template.Kind.PLAYBOOK  # without a value as before: playbook
        if data["kind"] == Template.Kind.ROLE:
            data["playbook"] = ""
            self.errors.pop("playbook", None)
            if not data.get("role_path") and "role_path" not in self.errors:
                self.add_error("role_path", _("Please enter the role, e.g. roles/firewall"))
            if "role_tasks" in data and not data["role_tasks"]:
                data["role_tasks"] = "main"
        else:
            data["role_path"] = data["role_tasks"] = ""
            self.errors.pop("role_path", None)
            self.errors.pop("role_tasks", None)
            if not data.get("playbook") and "playbook" not in self.errors:
                self.add_error("playbook", _("Please enter the path to the playbook"))
        self._fit_platform(data)
        self._check_in_repository(data)
        return data

    def _fit_platform(self, data) -> None:
        for name in self.NOT_FOR.get(data.get("platform") or "", ()):
            data[name] = {"become": False, "become_user": ""}.get(name)
            self.errors.pop(name, None)
        extra = data.get("extra_credentials")
        chosen = {c.pk for c in extra} if extra is not None else set()
        if login := data.get("login_credential"):
            chosen.add(login.pk)
        data["extra_credentials"] = Credential.objects.filter(project=self.project, pk__in=chosen)

    @staticmethod
    def _files_exist(data, snap) -> bool:
        target = (data.get("role_path") if data["kind"] == Template.Kind.ROLE else data.get("playbook")) or ""
        if any(target == m or target.startswith(m + "/") for m in snap.get("submodules") or []):
            return True  # in a submodule: not visible here, the job reports it
        files = {p for p, _s in snap["files"]}
        if data["kind"] == Template.Kind.ROLE:
            base = f"{(data.get('role_path') or '').strip().rstrip('/')}/tasks/{data.get('role_tasks') or 'main'}"
            return bool({f"{base}.yml", f"{base}.yaml"} & files)
        return data.get("playbook") in files

    def _check_in_repository(self, data) -> None:
        """Playbook, role and task file must exist in the branch. They are checked against the state the form has just
        read (cache); if there is none, saving does not start any Git access. If a file is missing, the branch is
        read again once"""
        from repos.git import GitError
        from repos.views import _snapshot, snapshot_cached

        repo = data.get("repository")
        snap = snapshot_cached(repo) if repo else None
        if not snap or self.errors:
            return
        if self._files_exist(data, snap):
            return
        # Maybe just pushed: read the branch again once before saving is rejected
        try:
            snap = _snapshot(repo, refresh=True)
        except GitError:
            return
        if self._files_exist(data, snap) or snap.get("truncated"):
            return  # very large repository, file list incomplete: do not reject wrongly
        files = {p for p, _s in snap["files"]}
        branch = {"branch": repo.branch}
        if data["kind"] == Template.Kind.ROLE and data.get("role_path"):
            role = data["role_path"].strip().rstrip("/")
            tasks = data.get("role_tasks") or "main"
            if not any(p.startswith(role + "/tasks/") for p in files):
                self.add_error("role_path", _("Role not found in the repository (branch %(branch)s)") % branch)
            elif not ({f"{role}/tasks/{tasks}.yml", f"{role}/tasks/{tasks}.yaml"} & files):
                self.add_error(
                    "role_tasks",
                    _("Task file %(file)s not found in this role (branch %(branch)s)")
                    % {"file": f"tasks/{tasks}.yml", **branch},
                )
        elif data.get("playbook") and data["playbook"] not in files:
            self.add_error("playbook", _("Playbook not found in the repository (branch %(branch)s)") % branch)

    def clean_labels(self):
        from playbooks.models import normalize_labels

        return normalize_labels(self.cleaned_data.get("labels", ""))

    def clean_timeout_seconds(self):
        v = self.cleaned_data["timeout_seconds"]
        if not 60 <= v <= 6 * 3600:
            raise ValidationError(_("Between 60 seconds and 6 hours"))
        return v

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        if commit:
            obj.save()
        return obj
