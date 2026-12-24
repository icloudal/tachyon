from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from board.models import Card
from playbooks.models import normalize_labels


def people(project):
    """Active members of the project, directly or through a team"""
    return (
        get_user_model()
        .objects.filter(is_active=True)
        .filter(Q(memberships__project=project) | Q(team_memberships__team__grants__project=project))
        .distinct()
        .order_by("username")
    )


class CardForm(forms.ModelForm):
    class Meta:
        model = Card
        fields = ["title", "text", "column", "priority", "assignee", "due", "labels", "template"]
        widgets = {
            "text": forms.Textarea(attrs={"rows": 6}),
            "labels": forms.TextInput(attrs={"placeholder": _("e.g. security, windows")}),
            "due": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        allowed = people(project)
        if self.instance.assignee_id:  # people who left the project stay on the card
            allowed = get_user_model().objects.filter(Q(pk__in=allowed.values("pk")) | Q(pk=self.instance.assignee_id))
        self.fields["assignee"].queryset = allowed
        self.fields["assignee"].empty_label = _("Nobody")
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = _("None")

    def clean_labels(self):
        return normalize_labels(self.cleaned_data["labels"])


MAX_STEPS = 50


def read_steps(post) -> list[dict]:
    """Checklist from the form. Empty lines are dropped"""
    done = set(post.getlist("step_done"))
    rows = enumerate(post.getlist("step")[: MAX_STEPS * 2])
    return [{"text": t.strip()[:200], "done": str(i) in done} for i, t in rows if t.strip()][:MAX_STEPS]
