from django import forms
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

from projects import icons
from projects.models import Project, ProjectAlias, ProjectImage, Role


class ProjectForm(forms.ModelForm):
    """Das Symbol zeichnet projects/_icon_field.html: «icon» ist die Wahl, «icon_png» ein neues Bild als Data-URL"""

    icon = forms.CharField(required=False, max_length=20)
    icon_png = forms.CharField(required=False)

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.old_icon = self.instance.icon

    def clean_slug(self):
        slug = self.cleaned_data.get("slug") or ""
        # Ein früherer Name eines anderen Projekts: dessen alte Adressen würden sonst hier landen
        if ProjectAlias.objects.filter(slug=slug).exclude(project=self.instance.pk).exists():
            raise forms.ValidationError(_("Dieser Kurzname gehörte zu einem anderen Projekt und leitet dorthin weiter"))
        return slug

    def text_fields(self) -> list:
        return [f for f in self if not f.name.startswith("icon")]

    def symbols(self) -> list[dict]:
        chosen = self["icon"].value() or ""
        return [{"name": n, "checked": n == chosen} for n in icons.SYMBOLS]

    def own_image(self) -> str:
        """Schon gespeichertes Bild"""
        return self.old_icon if self.old_icon.startswith("img-") else ""

    def clean(self):
        data = super().clean()
        icon, self.png = data.get("icon") or "", None
        if icon == "image" or icon.startswith("img-"):
            if data.get("icon_png"):
                try:
                    self.png = icons.read_image(data["icon_png"])
                except forms.ValidationError as exc:
                    self.add_error("icon", exc)
                    return data
                icon = icons.key(self.png)
            elif not self.own_image():
                self.add_error("icon", _("Bitte ein Bild wählen"))
            else:
                icon = self.old_icon
        elif icon and icon not in icons.SYMBOLS:
            self.add_error("icon", _("Unbekanntes Symbol"))
        data["icon"] = icon
        return data

    def save_image(self, project) -> None:
        """Nach dem Speichern des Projekts: Bild ablegen oder, wenn es nicht mehr gebraucht wird, löschen"""
        if self.png:
            ProjectImage.objects.update_or_create(project=project, defaults={"png": self.png})
        elif not project.icon.startswith("img-"):
            ProjectImage.objects.filter(project=project).delete()

    class Meta:
        model = Project
        fields = ["name", "slug", "description", "icon"]
        help_texts = {"slug": _("Steht in Adressen und API-Aufrufen")}
        widgets = {"slug": forms.TextInput(attrs={"data-slug-from": "name"})}


class ProjectEditForm(ProjectForm):
    class Meta(ProjectForm.Meta):
        help_texts = {"slug": _("Steht in Adressen und API-Aufrufen. Nach dem Ändern funktionieren die alten weiter")}
        widgets = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.old_slug = self.instance.slug
        self.fields["slug"].required = False  # leer: bleibt

    def clean_slug(self):
        return super().clean_slug() or self.old_slug

    def save_alias(self, project) -> None:
        """Nach dem Speichern: der frühere Kurzname führt weiterhin hierher"""
        if project.slug != self.old_slug:
            ProjectAlias.objects.filter(slug=project.slug).delete()  # zurück zu einem früheren eigenen Namen
            ProjectAlias.objects.create(slug=self.old_slug, project=project)


class MemberForm(forms.Form):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        users = get_user_model().objects.filter(is_active=True).order_by("username")
        self.fields["username"].choices = [("", _("Benutzer wählen"))] + [
            (u.username, f"{u.username} ({u.display_name})" if u.display_name else u.username) for u in users
        ]

    username = forms.ChoiceField(label=_("Benutzer"), error_messages={"invalid_choice": _("Benutzer nicht gefunden")})
    role = forms.ChoiceField(label=_("Rolle"), choices=Role.choices, initial=Role.GUEST)

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        user = get_user_model().objects.filter(username=name, is_active=True).first()
        if user is None:
            raise forms.ValidationError(_(_("Benutzer nicht gefunden")))
        self.user = user
        return name
