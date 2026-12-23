from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential, Kind
from environments.models import Environment
from inventories.models import Inventory
from playbooks.models import Template
from repos.models import Repository


class FoldSummary(str):
    """Zusammenfassung eines zugeklappten Abschnitts; «empty» steht da, wenn nichts vom Standard abweicht"""

    def __new__(cls, text: str, empty: str):
        obj = super().__new__(cls, text or empty)
        obj.empty, obj.changed = empty, bool(text)
        return obj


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
            "kind": _("«Rolle ausführen» startet eine Task-Datei einer Rolle, ohne eigenes Playbook im Repository"),
            "playbook": _("Pfad im Repository. Die Liste zeigt die Playbooks des gewählten Repositorys"),
            "role_path": _("Pfad zur Rolle. Die Liste zeigt die Rollen des gewählten Repositorys"),
            "role_tasks": _("Datei aus tasks/ ohne .yml, z. B. audit. Leer: main. defaults und vars der Rolle gelten"),
            "platform": _(
                "Danach richten sich Playbooks, Anmeldung und Felder. Linux gilt für alle Distributionen. "
                "«Andere oder gemischt» zeigt alles"
            ),
            "limit": _("Optional, z. B. web-0* oder web:!web-03"),
            "tags": _("Optional, durch Komma getrennt"),
            "skip_tags": _("Diese Tags auslassen, durch Komma getrennt"),
            "forks": _("Wie viele Hosts gleichzeitig (1 bis 100, Ansible-Standard 5)"),
            "verbosity": _("Mehr Details im Job-Output, z. B. zur Fehlersuche"),
            "timeout_seconds": _("Der Job wird danach abgebrochen"),
            "environment": _("Variablen und Umgebungsvariablen für alle Jobs dieses Templates"),
            "extra_vars": _("Bei gleichem Namen gilt der Wert hier vor dem aus dem Environment"),
        }

    login_credential = forms.ModelChoiceField(
        Credential.objects.none(),
        label=_("Anmeldung mit Benutzer und Passwort"),
        required=False,
        empty_label=_("Keine"),
        help_text=_("Credential eines Typs, der ansible_password setzt, z. B. «Windows (WinRM)»"),
    )
    # Was zu einem Zielsystem nicht passt: im Formular ausgeblendet (tachyon.js), beim Speichern geleert
    NOT_FOR = {
        "linux": ("login_credential",),
        "macos": ("login_credential",),
        "windows": ("become_credential", "become_user", "become"),
        "network": (),
        "": (),
    }

    # Abschnitte des Bearbeiten-Formulars: zuerst das Nötige, der Rest zugeklappt (siehe FOLDED)
    SECTIONS = (
        (
            "what",
            _("Allgemein"),
            "",
            ("platform", "name", "repository", "kind", "playbook", "role_path", "role_tasks"),
        ),
        (
            "where",
            _("Ziel und Anmeldung"),
            "",
            ("inventory", "limit", "ssh_credential", "login_credential"),
        ),
        (
            "access",
            _("Rechte und weitere Credentials"),
            "",
            (
                "become_credential",
                "become_user",
                "vault_credential",
                "galaxy_credential",
                "extra_credentials",
                "extra_ssh_credentials",
                "become",
            ),
        ),
        (
            "vars",
            _("Variablen"),
            _("Environment zuerst, die Variablen des Templates überschreiben gleichnamige"),
            ("environment", "extra_vars"),
        ),
        (
            "options",
            _("Tags und Ausführung"),
            "",
            (
                "tags",
                "skip_tags",
                "forks",
                "timeout_seconds",
                "verbosity",
                "require_check_hours",
                "diff",
                "install_requirements",
                "store_facts",
                "allow_concurrent",
            ),
        ),
        (
            "prompts",
            _("Beim Start abfragen"),
            _("Was hier angehakt ist, kann beim Start pro Job geändert werden"),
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
        ("info", _("Labels und Beschreibung"), "", ("labels", "description")),
    )

    # Zugeklappte Abschnitte und ihre Zusammenfassung, wenn nichts vom Standard abweicht
    FOLDED = {
        "access": _("Standardwerte"),
        "vars": _("Keine"),
        "options": _("Standardwerte"),
        "prompts": _("Nichts, der Job startet direkt"),
        "info": _("Keine"),
    }

    # Kürzere Namen für die Zusammenfassung, sonst gilt die Feldbeschriftung
    SHORT_LABELS = {
        "extra_vars": _("Zusätzliche Variablen"),
        "ask_inventory": _("Inventory"),
        "ask_limit": _("Limit"),
        "ask_tags": _("Tags"),
        "ask_variables": _("Variablen"),
        "ask_environment": _("Environment"),
        "ask_options": _("Ausführungsoptionen"),
        "survey_spec": _("Survey"),
    }

    def _mark_folded(self) -> None:
        """Name und Standardwert an die Felder: tachyon.js hält damit die Zusammenfassung aktuell"""
        for key, _title, _help, names in self.SECTIONS:
            for name in names if key in self.FOLDED else ():
                if name not in self.fields:
                    continue
                field = self.fields[name]
                field.widget.attrs["data-fold-label"] = self.SHORT_LABELS.get(name, field.label)
                if not isinstance(field, forms.ModelMultipleChoiceField):
                    default = Template._meta.get_field(name).get_default()
                    if isinstance(default, bool):
                        default = "1" if default else ""
                    field.widget.attrs["data-default"] = "" if default is None else str(default)

    def _deviation(self, name) -> str:
        """«Tags: audit», wenn das Feld vom Standard abweicht, sonst leer. Gleiche Regeln wie setupFolds im JS"""
        bf = self[name]
        value, attrs = bf.value(), bf.field.widget.attrs
        label = str(attrs["data-fold-label"])
        if isinstance(bf.field, forms.BooleanField):
            if bool(value) == bool(attrs["data-default"]):
                return ""
            return label if value else f"{label}: {gettext('aus')}"
        if isinstance(bf.field, forms.ModelMultipleChoiceField):
            chosen = {str(v) for v in bf.field.prepare_value(value) or []}
            text = ", ".join(str(text) for v, text in bf.field.choices if str(v) in chosen)
            return f"{label}: {text}" if text else ""
        text = "" if value is None else str(value).strip()
        if text in ("", attrs["data-default"]):
            return ""
        if isinstance(bf.field.widget, forms.Textarea):
            return label
        if isinstance(bf.field.widget, forms.Select):
            text = next((str(shown) for v, shown in bf.field.choices if str(v) == text), text)
        return f"{label}: {text}"

    def summary(self, key, names) -> FoldSummary:
        parts = [d for n in names if n in self.fields and (d := self._deviation(n))]
        return FoldSummary(" · ".join(parts), str(self.FOLDED[key]))

    def sections(self):
        out = []
        for key, title, help_text, names in self.SECTIONS:
            fields = [self[n] for n in names if n in self.fields]
            if not fields:
                continue
            folded = key in self.FOLDED
            collapsed = folded and not any(f.errors for f in fields)
            out.append((key, title, help_text, fields, self.summary(key, names) if folded else "", collapsed))
        return out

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
        # Anmeldungen mit Passwort stehen bei der Anmeldung, nicht unter «Weitere Credentials»
        logins = custom_creds.filter(credential_type__injectors__extra_vars__has_key="ansible_password")
        self.fields["login_credential"].queryset = logins
        if self.instance.pk:
            self.initial["login_credential"] = self.instance.extra_credentials.filter(pk__in=logins).first()
        elif "platform" not in self.initial:
            self.initial["platform"] = Template.Platform.LINUX
        custom_creds = custom_creds.exclude(pk__in=logins)
        self.fields["extra_credentials"].queryset = custom_creds
        self.fields["extra_credentials"].widget = forms.CheckboxSelectMultiple()
        self.fields["extra_credentials"].widget.choices = self.fields["extra_credentials"].choices
        # Nur anbieten, was es im Projekt gibt: eine Auswahl mit «Keine» als einzigem Eintrag hilft niemandem
        if not custom_creds.exists():
            del self.fields["extra_credentials"]
        for f in ("vault_credential", "become_credential", "galaxy_credential"):
            if not self.fields[f].queryset.exists():
                del self.fields[f]
        # Diese Auswahl bleibt: Windows ohne Anmeldung geht nicht, und so sieht man, was noch fehlt
        if not logins.exists():
            self.fields["login_credential"].empty_label = _("Noch keine im Projekt")
        self.fields["kind"].required = False
        self.fields["environment"].queryset = Environment.objects.filter(project=project)
        self.fields["environment"].empty_label = _("Keines")
        for f in ("ssh_credential", "vault_credential", "become_credential", "galaxy_credential"):
            if f in self.fields:
                self.fields[f].empty_label = _("Keine")
        self.fields["platform"].required = False
        self.fields["platform"].choices = Template.Platform.choices
        for platform, names in self.NOT_FOR.items():
            for f in names:
                if f in self.fields:
                    attrs = self.fields[f].widget.attrs
                    attrs["data-not-for"] = f"{attrs.get('data-not-for', '')} {platform}".strip()
        for f in ("repository", "inventory"):
            self.fields[f].empty_label = _("Bitte wählen")
        self._mark_folded()

    def clean_extra_ssh_credentials(self):
        from runner.job import MAX_EXTRA_SSH_KEYS

        chosen = self.cleaned_data["extra_ssh_credentials"]
        main = self.cleaned_data.get("ssh_credential")
        if chosen and main is None:
            raise ValidationError(_("Bitte zuerst den SSH-Key für die Hosts wählen"))
        if main is not None:
            chosen = chosen.exclude(pk=main.pk)
        if chosen.count() > MAX_EXTRA_SSH_KEYS:
            raise ValidationError(
                _("Höchstens %(n)s weitere SSH-Keys: Server brechen nach zu vielen Versuchen ab")
                % {"n": MAX_EXTRA_SSH_KEYS}
            )
        return chosen

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Template.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name

    def clean(self):
        data = super().clean()
        data["kind"] = data.get("kind") or Template.Kind.PLAYBOOK  # ohne Angabe wie bisher: Playbook
        if data["kind"] == Template.Kind.ROLE:
            data["playbook"] = ""
            self.errors.pop("playbook", None)
            if not data.get("role_path") and "role_path" not in self.errors:
                self.add_error("role_path", _("Bitte die Rolle angeben, z. B. roles/firewall"))
            if "role_tasks" in data and not data["role_tasks"]:
                data["role_tasks"] = "main"
        else:
            data["role_path"] = data["role_tasks"] = ""
            self.errors.pop("role_path", None)
            self.errors.pop("role_tasks", None)
            if not data.get("playbook") and "playbook" not in self.errors:
                self.add_error("playbook", _("Bitte den Pfad zum Playbook angeben"))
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
            return True  # in einem Submodul: hier nicht einsehbar, der Job meldet es
        files = {p for p, _s in snap["files"]}
        if data["kind"] == Template.Kind.ROLE:
            base = f"{(data.get('role_path') or '').strip().rstrip('/')}/tasks/{data.get('role_tasks') or 'main'}"
            return bool({f"{base}.yml", f"{base}.yaml"} & files)
        return data.get("playbook") in files

    def _check_in_repository(self, data) -> None:
        """Playbook, Rolle und Task-Datei müssen im Branch existieren. Geprüft wird gegen den Stand, den das
        Formular gerade gelesen hat (Zwischenspeicher); ist keiner da, startet das Speichern keinen Git-Zugriff.
        Fehlt eine Datei, wird der Branch einmal neu gelesen"""
        from repos.git import GitError
        from repos.views import _snapshot, snapshot_cached

        repo = data.get("repository")
        snap = snapshot_cached(repo) if repo else None
        if not snap or self.errors:
            return
        if self._files_exist(data, snap):
            return
        # Vielleicht gerade erst gepusht: Branch einmal neu lesen, bevor das Speichern abgelehnt wird
        try:
            snap = _snapshot(repo, refresh=True)
        except GitError:
            return
        if self._files_exist(data, snap) or snap.get("truncated"):
            return  # sehr grosses Repository, Dateiliste unvollständig: nicht zu Unrecht ablehnen
        files = {p for p, _s in snap["files"]}
        branch = {"branch": repo.branch}
        if data["kind"] == Template.Kind.ROLE and data.get("role_path"):
            role = data["role_path"].strip().rstrip("/")
            tasks = data.get("role_tasks") or "main"
            if not any(p.startswith(role + "/tasks/") for p in files):
                self.add_error("role_path", _("Rolle nicht im Repository gefunden (Branch %(branch)s)") % branch)
            elif not ({f"{role}/tasks/{tasks}.yml", f"{role}/tasks/{tasks}.yaml"} & files):
                self.add_error(
                    "role_tasks",
                    _("Task-Datei %(file)s nicht in dieser Rolle gefunden (Branch %(branch)s)")
                    % {"file": f"tasks/{tasks}.yml", **branch},
                )
        elif data.get("playbook") and data["playbook"] not in files:
            self.add_error("playbook", _("Playbook nicht im Repository gefunden (Branch %(branch)s)") % branch)

    def clean_labels(self):
        from playbooks.models import normalize_labels

        return normalize_labels(self.cleaned_data.get("labels", ""))

    def clean_timeout_seconds(self):
        v = self.cleaned_data["timeout_seconds"]
        if not 60 <= v <= 6 * 3600:
            raise ValidationError(_("Zwischen 60 Sekunden und 6 Stunden"))
        return v

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        if commit:
            obj.save()
        return obj
