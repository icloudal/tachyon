from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential, Kind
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
            "inventory",
            "ssh_credential",
            "vault_credential",
            "become_credential",
            "galaxy_credential",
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
            "ask_inventory",
            "ask_limit",
            "ask_tags",
            "ask_variables",
            "ask_environment",
            "ask_options",
            "survey_spec",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
            "extra_vars": forms.Textarea(attrs={"rows": 5, "spellcheck": "false", "data-yaml": "extra_vars"}),
            "survey_spec": forms.Textarea(
                attrs={
                    "rows": 7,
                    "spellcheck": "false",
                    "class": "mono",
                    "data-yaml": "survey",
                    "placeholder": (
                        "- var: zielumgebung\n  label: Umgebung\n  type: choice\n"
                        "  choices: [test, prod]\n  required: true"
                    ),
                }
            ),
            "role_path": forms.TextInput(attrs={"list": "role-paths", "spellcheck": "false"}),
            "role_tasks": forms.TextInput(attrs={"list": "role-tasks", "spellcheck": "false", "placeholder": "main"}),
        }
        help_texts = {
            "kind": _("«Rolle ausführen» startet eine Task-Datei einer Rolle, ohne eigenes Playbook im Repository"),
            "playbook": _("Pfad im Repository, z. B. playbooks/zertifikate.yml"),
            "role_path": _("Pfad zur Rolle, z. B. roles/firewall. «Rollen laden» liest die Rollen aus dem Repository"),
            "role_tasks": _("Datei aus tasks/ ohne .yml, z. B. audit. Leer: main. defaults und vars der Rolle gelten"),
            "limit": _("Optional, z. B. web-0* oder web:!web-03"),
            "tags": _("Optional, durch Komma getrennt"),
            "skip_tags": _("Diese Tags auslassen, durch Komma getrennt"),
            "forks": _("Wie viele Hosts gleichzeitig (1 bis 100, Ansible-Standard 5)"),
            "verbosity": _("Mehr Details im Job-Output, z. B. zur Fehlersuche"),
            "timeout_seconds": _("Der Job wird danach abgebrochen"),
            "environment": _("Variablen und Umgebungsvariablen für alle Jobs dieses Templates"),
            "extra_vars": _("Bei gleichem Namen gilt der Wert hier vor dem aus dem Environment"),
        }

    # Abschnitte des Bearbeiten-Formulars: von «was» über «wo» bis zu den Optionen
    SECTIONS = (
        ("general", _("Allgemein"), "", ("name", "labels", "description")),
        (
            "what",
            _("Was ausführen"),
            _("Playbook oder Rolle aus einem Repository"),
            ("repository", "kind", "playbook", "role_path", "role_tasks"),
        ),
        (
            "where",
            _("Wo und mit welcher Anmeldung"),
            _("Hosts aus dem Inventory, Anmeldung per Credential"),
            ("inventory", "ssh_credential", "become_credential", "vault_credential", "galaxy_credential"),
        ),
        (
            "vars",
            _("Variablen"),
            _("Environment zuerst, die Variablen des Templates überschreiben gleichnamige"),
            ("environment", "extra_vars"),
        ),
        (
            "options",
            _("Ausführung"),
            "",
            (
                "limit",
                "tags",
                "skip_tags",
                "forks",
                "verbosity",
                "timeout_seconds",
                "become_user",
                "become",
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
    )

    def sections(self):
        out = []
        for key, title, help_text, names in self.SECTIONS:
            fields = [self[n] for n in names if n in self.fields]
            if fields:
                out.append((key, title, help_text, fields))
        return out

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        creds = Credential.objects.filter(project=project)
        self.fields["repository"].queryset = Repository.objects.filter(project=project)
        self.fields["inventory"].queryset = Inventory.objects.filter(project=project)
        self.fields["ssh_credential"].queryset = creds.filter(kind=Kind.SSH_KEY)
        self.fields["vault_credential"].queryset = creds.filter(kind=Kind.VAULT_PASSWORD)
        self.fields["become_credential"].queryset = creds.filter(kind=Kind.PASSWORD)
        self.fields["galaxy_credential"].queryset = creds.filter(kind=Kind.GALAXY)
        self.fields["kind"].required = False
        self.fields["environment"].queryset = Environment.objects.filter(project=project)
        self.fields["environment"].empty_label = _("Keines")
        for f in ("ssh_credential", "vault_credential", "become_credential", "galaxy_credential"):
            self.fields[f].empty_label = _("Keine")
        for f in ("repository", "inventory"):
            self.fields[f].empty_label = _("Bitte wählen")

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
        return data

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
