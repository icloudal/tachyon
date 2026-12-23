from django import forms
from django.contrib.auth import authenticate, get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.utils.translation import gettext_lazy as _

from accounts import throttle
from accounts.client_ip import client_ip

FAILED = _("Anmeldung fehlgeschlagen")
LOCKED = _("Zu viele Versuche, bitte später erneut versuchen")


class LoginForm(AuthenticationForm):
    error_messages = {"invalid_login": FAILED, "inactive": FAILED}

    def _ip(self) -> str:
        return client_ip(self.request) if self.request else ""

    def clean(self):
        username = self.cleaned_data.get("username") or ""
        password = self.cleaned_data.get("password") or ""
        ip = self._ip()
        if not throttle.acquire(username, ip):
            raise forms.ValidationError(LOCKED, code="locked")
        self.user_cache = authenticate(self.request, username=username, password=password)
        if self.user_cache is None or not self.user_cache.is_active:
            raise forms.ValidationError(FAILED, code="invalid_login")
        throttle.succeeded(username, ip)
        return self.cleaned_data


# --- Benutzerverwaltung (nur Administratoren) ---

ADMIN_HELP = _("Darf Benutzer verwalten und sieht alle Projekte")
CREATOR_HELP = _("Darf neue Projekte anlegen und wird dort Owner")


def _password_fields():
    return (
        forms.CharField(
            label=_("Passwort"),
            strip=False,
            widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
            help_text=_("Mindestens 12 Zeichen, nicht nur Zahlen, kein häufiges Passwort"),
        ),
        forms.CharField(
            label=_("Passwort wiederholen"),
            strip=False,
            widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        ),
    )


def _check_passwords(form, user):
    p1 = form.cleaned_data.get("password1")
    p2 = form.cleaned_data.get("password2")
    if p1 and p2 and p1 != p2:
        form.add_error("password2", _("Die Passwörter stimmen nicht überein"))
        return
    if p1:
        try:
            password_validation.validate_password(p1, user=user)
        except forms.ValidationError as exc:
            form.add_error("password1", exc)


class UserCreateForm(forms.ModelForm):
    is_admin = forms.BooleanField(label=_("Administrator"), required=False, help_text=ADMIN_HELP)
    can_create_projects = forms.BooleanField(label=_("Darf Projekte anlegen"), required=False, help_text=CREATOR_HELP)

    class Meta:
        model = get_user_model()
        fields = ["username", "display_name", "email"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["password1"], self.fields["password2"] = _password_fields()
        self.order_fields(["username", "display_name", "email", "password1", "password2"])
        self.fields["username"].help_text = _("Für die Anmeldung, Buchstaben, Ziffern und @ . + - _")

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=name).exists():
            raise forms.ValidationError(_("Benutzername ist schon vergeben"))
        return name

    def clean(self):
        data = super().clean()
        probe = get_user_model()(
            username=data.get("username", ""), email=data.get("email", ""), display_name=data.get("display_name", "")
        )
        _check_passwords(self, probe)
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        user.is_superuser = self.cleaned_data["is_admin"]
        user.is_staff = self.cleaned_data["is_admin"] or self.cleaned_data["can_create_projects"]
        if commit:
            user.save()
        return user


class UserEditForm(forms.ModelForm):
    is_active = forms.BooleanField(
        label=_("Aktiv"), required=False, help_text=_("Gesperrte Benutzer können sich nicht anmelden")
    )
    is_admin = forms.BooleanField(label=_("Administrator"), required=False, help_text=ADMIN_HELP)
    can_create_projects = forms.BooleanField(label=_("Darf Projekte anlegen"), required=False, help_text=CREATOR_HELP)

    class Meta:
        model = get_user_model()
        fields = ["display_name", "email"]

    def __init__(self, *args, acting_user, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        u = self.instance
        self.fields["is_active"].initial = u.is_active
        self.fields["is_admin"].initial = u.is_superuser
        self.fields["can_create_projects"].initial = u.is_staff

    def clean(self):
        data = super().clean()
        if self.instance.pk == self.acting_user.pk and not (data.get("is_active") and data.get("is_admin")):
            raise forms.ValidationError(_("Du kannst dich nicht selbst sperren oder dir die Admin-Rechte entziehen"))
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_active = self.cleaned_data["is_active"]
        user.is_superuser = self.cleaned_data["is_admin"]
        user.is_staff = self.cleaned_data["is_admin"] or self.cleaned_data["can_create_projects"]
        if commit:
            user.save()
        return user


class PasswordChangeForm(forms.Form):
    """Eigenes Passwort ändern: das bisherige ist nötig, mit derselben Sperre wie bei der Anmeldung"""

    def __init__(self, *args, user, ip="", **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.user, self.ip = user, ip
        self.fields["current"] = forms.CharField(
            label=_("Bisheriges Passwort"),
            strip=False,
            widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        )
        self.fields["password1"], self.fields["password2"] = _password_fields()
        self.fields["password1"].label = _("Neues Passwort")

    def clean(self):
        data = super().clean()
        _check_passwords(self, self.user)
        if self.errors or not data.get("current"):
            return data
        # Erst prüfen, wenn der Rest stimmt: ein Tippfehler beim neuen Passwort zählt nicht als Fehlversuch
        name = f"passwort:{self.user.get_username()}"
        if not throttle.acquire(name, self.ip):
            self.add_error("current", LOCKED)
        elif not self.user.check_password(data["current"]):
            self.add_error("current", _("Das Passwort stimmt nicht"))
        else:
            throttle.succeeded(name, self.ip)
            if data["current"] == data["password1"]:
                self.add_error("password1", _("Bitte ein anderes Passwort als bisher wählen"))
        return data


class PasswordSetForm(forms.Form):
    def __init__(self, *args, user, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["password1"], self.fields["password2"] = _password_fields()
        self.fields["password1"].label = _("Neues Passwort")

    def clean(self):
        data = super().clean()
        _check_passwords(self, self.user)
        return data
