"""Ad-hoc-Befehle: ein Ansible-Modul direkt auf Hosts ausführen, ohne Playbook

Nur für Projekt-Rollen mit Bearbeiten-Recht (Maintainer, Owner), weil z. B. «shell» beliebige Befehle auf den Hosts
ausführt. Erlaubte Module: TACHYON_ADHOC_MODULES. Argumente ohne Jinja, damit nichts im Runner ausgewertet wird
"""

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods

from audit.record import record
from credentials.models import Kind, password_logins
from playbooks.models import Template, validate_limit
from projects.permissions import get_project_or_404
from runs.models import Run
from systemconfig import runtime


def for_windows(module: str) -> bool:
    """Module für Windows heissen win_… (Collections ansible.windows, community.windows); andere laufen dort nicht"""
    return module.rpartition(".")[2].startswith("win_")


def usual_system(project) -> str:
    """Zielsystem, das zum Projekt passt: nach den Credentials, sonst wie beim zuletzt geänderten Job-Template"""
    if password_logins(project).exists() and not project.credentials.filter(kind=Kind.SSH_KEY).exists():
        return "windows"
    last = project.templates.order_by("-updated_at").values_list("platform", flat=True).first()
    return {None: "linux", "network": ""}.get(last, last)


class AdhocForm(forms.Form):
    platform = forms.ChoiceField(
        label=gettext_lazy("Zielsystem"),
        required=False,
        choices=[c for c in Template.Platform.choices if c[0] != Template.Platform.NETWORK],
        widget=forms.Select(attrs={"data-choice": ""}),
    )
    inventory = forms.ModelChoiceField(label=gettext_lazy("Inventory"), queryset=None, empty_label=None)
    pattern = forms.CharField(
        label=gettext_lazy("Hosts"),
        initial="all",
        max_length=500,
        help_text=gettext_lazy("Host-Muster, z. B. all, webserver oder web01:web02"),
    )
    module = forms.ChoiceField(label=gettext_lazy("Modul"))
    args = forms.CharField(
        label=gettext_lazy("Argumente"),
        required=False,
        max_length=4000,
        widget=forms.TextInput(attrs={"spellcheck": "false", "class": "mono", "placeholder": "uptime"}),
        help_text=gettext_lazy("Wie bei ansible -a, z. B. «uptime» oder «name=nginx state=restarted»"),
    )
    credential = forms.ModelChoiceField(label=gettext_lazy("SSH-Key"), queryset=None, required=False)
    login_credential = forms.ModelChoiceField(
        label=gettext_lazy("Anmeldung mit Benutzer und Passwort"),
        queryset=None,
        required=False,
        help_text=gettext_lazy("Credential eines Typs, der ansible_password setzt, z. B. «Windows (WinRM)»"),
    )
    become = forms.BooleanField(label=gettext_lazy("become (sudo)"), required=False)
    become_credential = forms.ModelChoiceField(label=gettext_lazy("become-Passwort"), queryset=None, required=False)
    forks = forms.IntegerField(label=gettext_lazy("Forks"), initial=5, min_value=1, max_value=100)
    verbosity = forms.TypedChoiceField(
        label=gettext_lazy("Verbosity"),
        coerce=int,
        initial=0,
        choices=[(0, "normal"), (1, "-v"), (2, "-vv"), (3, "-vvv")],
    )

    # Was zu einem Zielsystem nicht passt: im Formular ausgeblendet (tachyon.js), beim Start weggelassen
    NOT_FOR = {
        "linux": ("login_credential",),
        "macos": ("login_credential",),
        "windows": ("credential", "become", "become_credential"),
    }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["inventory"].queryset = project.inventories.order_by("name")
        creds = project.credentials.order_by("name")
        self.fields["credential"].queryset = creds.filter(kind=Kind.SSH_KEY)
        self.fields["become_credential"].queryset = creds.filter(kind=Kind.PASSWORD)
        self.fields["credential"].empty_label = _("aus Inventory")
        self.fields["become_credential"].empty_label = _("Keines")
        logins = self.fields["login_credential"]
        logins.queryset = password_logins(project).order_by("name")
        logins.empty_label = _("aus Inventory") if logins.queryset.exists() else _("Noch keine im Projekt")
        self.fields["module"].choices = [(m, m) for m in runtime.get().adhoc_modules]
        self.initial["platform"] = usual_system(project)
        for system, names in self.NOT_FOR.items():
            for name in names:
                attrs = self.fields[name].widget.attrs
                attrs["data-not-for"] = f"{attrs.get('data-not-for', '')} {system}".strip()

    def clean_pattern(self):
        value = self.cleaned_data["pattern"].strip() or "all"
        validate_limit(value)
        if value.startswith("-"):
            raise ValidationError(_("Ungültiges Host-Muster"))
        return value

    def clean_args(self):
        value = self.cleaned_data["args"]
        if any(d in value for d in ("{{", "{%", "{#")):
            raise ValidationError(_("Jinja-Ausdrücke ({{ … }}) sind in Antworten nicht erlaubt"))
        return value

    def clean(self):
        data = super().clean()
        system, module = data.get("platform"), data.get("module", "")
        if module and system and (system == "windows") != for_windows(module):
            self.add_error("module", _("Dieses Modul läuft nicht auf dem gewählten Zielsystem"))
        for name in self.NOT_FOR.get(system, ()):
            data[name] = False if name == "become" else None
        return data

    def options(self) -> dict:
        d = self.cleaned_data
        return {
            "module": d["module"],
            "args": d["args"],
            "pattern": d["pattern"],
            "credential": d["credential"].pk if d["credential"] else None,
            "login_credential": d["login_credential"].pk if d["login_credential"] else None,
            "become": d["become"],
            "become_credential": d["become_credential"].pk if d["become_credential"] else None,
            "forks": d["forks"],
            "verbosity": d["verbosity"],
        }


def start_adhoc(project, inventory, options: dict, mode: str, user, *, request=None, rerun_of=None, enqueue_fn=None):
    from runs.service import enqueue
    from schedules import windows

    windows.check(project, inventory, mode)
    with transaction.atomic():
        run = Run.objects.create(
            project=project,
            template=None,
            template_name=f"Ad-hoc: {options['module']}",
            inventory=inventory,
            inventory_name=inventory.name,
            limit=options["pattern"],
            mode=mode,
            adhoc=options,
            launched=True,
            created_by=user,
            rerun_of=rerun_of,
        )
        record(
            "run.adhoc",
            actor=user,
            project=project,
            target=str(run.pk),
            data={
                "module": options["module"],
                "arguments": options["args"],
                "hosts": options["pattern"],
                "inventory": inventory.name,
                "mode": mode,
                **({"rerun_of": rerun_of.pk} if rerun_of else {}),
            },
            request=request,
        )
        (enqueue_fn or enqueue)(run)
    return run


@login_required
@require_http_methods(["GET", "POST"])
def adhoc_view(request, slug):
    project = get_project_or_404(request.user, slug, "edit")
    form = AdhocForm(request.POST or None, project=project)
    mode = request.POST.get("mode", "run")
    if mode not in Run.Mode.values:
        mode = "run"
    if request.method == "POST" and form.is_valid():
        from runs import views

        try:
            run = start_adhoc(
                project,
                form.cleaned_data["inventory"],
                form.options(),
                mode,
                request.user,
                request=request,
                enqueue_fn=lambda r: views.enqueue(r),
            )
        except ValidationError as exc:
            for msg in exc.messages:
                form.add_error(None, msg)
        else:
            return redirect("runs:detail", slug=slug, pk=run.pk)
    if not project.inventories.exists():
        messages.info(request, _("Lege zuerst ein Inventory an"))
    return render(request, "runs/adhoc.html", {"project": project, "form": form, "mode": mode})
