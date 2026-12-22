from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from projects import runner
from projects.models import Project, RunnerProfile


class RunnerProfileForm(forms.ModelForm):
    projects = forms.ModelMultipleChoiceField(
        label=_("Projekte"),
        queryset=Project.objects.order_by("name"),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("Jobs dieser Projekte laufen mit diesem Profil"),
    )

    class Meta:
        model = RunnerProfile
        fields = ["name", "slug", "description", "node_selector_yaml", "tolerations_yaml", "cpu_limit", "memory_limit"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
            "node_selector_yaml": forms.Textarea(
                attrs={"rows": 3, "spellcheck": "false", "placeholder": "tachyon/zone: dmz"}
            ),
            "tolerations_yaml": forms.Textarea(
                attrs={
                    "rows": 4,
                    "spellcheck": "false",
                    "placeholder": "- key: dmz\n  operator: Exists\n  effect: NoSchedule",
                }
            ),
            "cpu_limit": forms.TextInput(attrs={"placeholder": "1"}),
            "memory_limit": forms.TextInput(attrs={"placeholder": "1Gi"}),
        }
        help_texts = {
            "node_selector_yaml": _("Nur Knoten mit diesen Labels; leer: alle Knoten"),
            "tolerations_yaml": _("Erlaubt Knoten mit diesen Taints, z. B. reservierte DMZ-Knoten"),
            "cpu_limit": _("Leer: Wert aus den Einstellungen"),
            "memory_limit": _("Leer: Wert aus den Einstellungen"),
        }

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["projects"].initial = list(self.instance.projects.values_list("pk", flat=True))

    def clean(self):
        data = super().clean()
        for name, parse, attr in (
            ("node_selector_yaml", runner.parse_node_selector, "parsed_selector"),
            ("tolerations_yaml", runner.parse_tolerations, "parsed_tolerations"),
        ):
            try:
                setattr(self, attr, parse(data.get(name, "")))
            except ValidationError as exc:
                self.add_error(name, exc)
        if data.get("cpu_limit") and not runner.CPU.match(data["cpu_limit"]):
            self.add_error("cpu_limit", _("z. B. 1, 2 oder 500m"))
        if data.get("memory_limit") and not runner.MEMORY.match(data["memory_limit"]):
            self.add_error("memory_limit", _("z. B. 512Mi oder 2Gi"))
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.node_selector, obj.tolerations = self.parsed_selector, self.parsed_tolerations
        obj.save()
        chosen = set(self.cleaned_data.get("projects") or [])
        Project.objects.filter(runner_profile=obj).exclude(pk__in=[p.pk for p in chosen]).update(runner_profile=None)
        Project.objects.filter(pk__in=[p.pk for p in chosen]).update(runner_profile=obj)
        return obj


def _admin(request):
    if not request.user.is_superuser:
        raise PermissionDenied


@login_required
def profile_list(request):
    _admin(request)
    return render(
        request, "projects/runner_list.html", {"profiles": RunnerProfile.objects.prefetch_related("projects")}
    )


@login_required
@require_http_methods(["GET", "POST"])
def profile_edit(request, pk=None):
    _admin(request)
    instance = get_object_or_404(RunnerProfile, pk=pk) if pk else None
    form = RunnerProfileForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        record(
            "runner_profile.update" if instance else "runner_profile.create",
            actor=request.user,
            target=obj.name,
            data={
                "node_selector": obj.node_selector,
                "tolerations": len(obj.tolerations),
                "projects": sorted(obj.projects.values_list("slug", flat=True)),
            },
            request=request,
        )
        return redirect("runnerprofiles:list")
    return render(request, "projects/runner_edit.html", {"form": form})


@login_required
@require_POST
def profile_delete(request, pk):
    _admin(request)
    obj = get_object_or_404(RunnerProfile, pk=pk)
    name = obj.name
    obj.delete()
    record("runner_profile.delete", actor=request.user, target=name, request=request)
    return redirect("runnerprofiles:list")
