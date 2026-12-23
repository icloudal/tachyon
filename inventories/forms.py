from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from inventories.known_hosts import validate_known_hosts
from inventories.models import Inventory, validate_repo_path
from inventories.parse import InventoryError, parse_static
from repos.models import Repository
from tachyon.text import to_lf


class InventoryForm(forms.ModelForm):
    class Meta:
        model = Inventory
        fields = [
            "name",
            "kind",
            "source",
            "credential",
            "fmt",
            "content",
            "repository",
            "path",
            "sources",
            "pattern",
            "ssh_known_hosts",
            "description",
        ]
        widgets = {
            "content": forms.Textarea(attrs={"rows": 14, "spellcheck": "false", "data-yaml": "inventory"}),
            "path": forms.TextInput(attrs={"data-suggest": "repo-inventories", "spellcheck": "false"}),
            "ssh_known_hosts": forms.Textarea(attrs={"rows": 4, "spellcheck": "false"}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }
        help_texts = {
            "content": _(
                "Statisch: INI oder YAML ohne Plugins und Skripte. Dynamisch: Konfiguration des Plugins, ohne "
                "Zugangsdaten"
            ),
            "path": _("Zum Beispiel inventories/prod.ini"),
            "ssh_known_hosts": (
                _("Zeilen im Format von known_hosts. Ohne passenden Eintrag verweigert Ansible die Verbindung")
            ),
        }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.tree = None
        self.fields["repository"].queryset = Repository.objects.filter(project=project)
        self.fields["repository"].empty_label = _("Bitte wählen")
        self.fields["fmt"].required = False
        from credentials.models import Credential

        self.fields["credential"].queryset = Credential.objects.filter(project=project, kind__in=["proxmox", "azure"])
        self.fields["credential"].empty_label = _("Bitte wählen")
        self.fields["source"].choices = [("", _("Bitte wählen")), *Inventory.Source.choices]
        sources = Inventory.objects.filter(project=project, kind__in=[Inventory.Kind.STATIC, Inventory.Kind.PLUGIN])
        if self.instance.pk:
            sources = sources.exclude(pk=self.instance.pk)
        self.fields["sources"].queryset = sources
        self.fields["sources"].widget = forms.CheckboxSelectMultiple(attrs={"data-inv-kind": "combined"})
        self.fields["sources"].widget.choices = self.fields["sources"].choices
        self.fields["sources"].help_text = _("Statische und dynamische Inventories dieses Projekts")
        self.fields["pattern"].widget.attrs.update({"spellcheck": "false", "placeholder": "webserver:&prod"})

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Inventory.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name

    def clean_content(self):
        return to_lf(self.cleaned_data.get("content", ""))

    def clean_ssh_known_hosts(self):
        value = to_lf(self.cleaned_data.get("ssh_known_hosts", "")).strip()
        validate_known_hosts(value)
        return value

    def clean(self):
        data = super().clean()
        if data.get("kind") == Inventory.Kind.STATIC:
            try:
                self.tree = parse_static(data.get("content", ""), data.get("fmt") or "ini")
            except InventoryError as exc:
                self.add_error("content", str(exc))
            data["repository"], data["path"] = None, ""
        elif data.get("kind") == Inventory.Kind.REPO:
            if not data.get("repository"):
                self.add_error("repository", _("Bitte ein Repository wählen"))
            try:
                validate_repo_path(data.get("path", ""))
            except ValidationError as exc:
                self.add_error("path", exc)
            data["content"] = ""
        if data.get("kind") == Inventory.Kind.COMBINED:
            from playbooks.models import validate_limit

            if not data.get("sources"):
                self.add_error("sources", _("Bitte mindestens eine Quelle wählen"))
            if data.get("pattern"):
                try:
                    validate_limit(data["pattern"])
                except ValidationError as exc:
                    self.add_error("pattern", exc)
            data["repository"], data["path"], data["content"] = None, "", ""
        else:
            data["sources"], data["pattern"] = [], ""
        if data.get("kind") == Inventory.Kind.PLUGIN:
            from inventories.dynamic import SOURCES, validate_config

            source = data.get("source")
            if source not in SOURCES:
                self.add_error("source", _("Bitte eine Quelle wählen"))
            else:
                try:
                    validate_config(source, data.get("content", ""))
                except ValidationError as exc:
                    self.add_error("content", exc)
                cred = data.get("credential")
                if not cred or cred.kind != SOURCES[source]["credential"]:
                    self.add_error(
                        "credential",
                        _("Bitte ein Credential der Art «%(k)s» wählen")
                        % {"k": dict(Inventory.Source.choices)[source]},
                    )
            data["repository"], data["path"] = None, ""
        else:
            data["source"], data["credential"] = "", None
        data["fmt"] = data.get("fmt") or Inventory.Format.INI
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        obj.host_count = self.tree.host_count if self.tree else 0
        if obj.kind == Inventory.Kind.STATIC:
            obj.host_names = sorted(self.tree.hosts) if self.tree else []
        elif obj.kind != Inventory.Kind.REPO or {"kind", "repository", "path"} & set(self.changed_data):
            obj.host_names = None  # andere Quelle: neu lesen
        if obj.kind == Inventory.Kind.COMBINED:
            obj.host_count = 0
        if obj.kind == Inventory.Kind.REPO:
            obj.content = ""
        else:
            obj.repository, obj.path = None, ""
        if commit:
            obj.save()
            self._save_m2m()
        return obj
