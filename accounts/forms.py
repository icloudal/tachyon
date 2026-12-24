from django import forms
from django.contrib.auth import authenticate, get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.utils.translation import gettext_lazy as _

from accounts import throttle
from accounts.client_ip import client_ip

FAILED = _("Sign-in failed")
LOCKED = _("Too many attempts, please try again later")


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


# --- User management (administrators only) ---

ADMIN_HELP = _("Can manage users and sees all projects")
CREATOR_HELP = _("Can create new projects and becomes their owner")


def _password_fields():
    return (
        forms.CharField(
            label=_("Password"),
            strip=False,
            widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
            help_text=_("At least 12 characters, not only digits, not a common password"),
        ),
        forms.CharField(
            label=_("Repeat password"),
            strip=False,
            widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        ),
    )


def _check_passwords(form, user):
    p1 = form.cleaned_data.get("password1")
    p2 = form.cleaned_data.get("password2")
    if p1 and p2 and p1 != p2:
        form.add_error("password2", _("The passwords do not match"))
        return
    if p1:
        try:
            password_validation.validate_password(p1, user=user)
        except forms.ValidationError as exc:
            form.add_error("password1", exc)


class UserCreateForm(forms.ModelForm):
    is_admin = forms.BooleanField(label=_("Administrator"), required=False, help_text=ADMIN_HELP)
    can_create_projects = forms.BooleanField(label=_("Can create projects"), required=False, help_text=CREATOR_HELP)

    class Meta:
        model = get_user_model()
        fields = ["username", "display_name", "email"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["password1"], self.fields["password2"] = _password_fields()
        self.order_fields(["username", "display_name", "email", "password1", "password2"])
        self.fields["username"].help_text = _("For signing in: letters, digits and @ . + - _")

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=name).exists():
            raise forms.ValidationError(_("Username is already taken"))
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
    is_active = forms.BooleanField(label=_("Active"), required=False, help_text=_("Locked users cannot sign in"))
    is_admin = forms.BooleanField(label=_("Administrator"), required=False, help_text=ADMIN_HELP)
    can_create_projects = forms.BooleanField(label=_("Can create projects"), required=False, help_text=CREATOR_HELP)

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
            raise forms.ValidationError(_("You cannot lock yourself or remove your own admin rights"))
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
    """Change your own password: requires the current one, with the same lockout as the sign-in"""

    def __init__(self, *args, user, ip="", **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.user, self.ip = user, ip
        self.fields["current"] = forms.CharField(
            label=_("Current password"),
            strip=False,
            widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        )
        self.fields["password1"], self.fields["password2"] = _password_fields()
        self.fields["password1"].label = _("New password")

    def clean(self):
        data = super().clean()
        _check_passwords(self, self.user)
        if self.errors or not data.get("current"):
            return data
        # Check this only when everything else is valid: a typo in the new password does not count as a failed
        # attempt
        name = f"password:{self.user.get_username()}"
        if not throttle.acquire(name, self.ip):
            self.add_error("current", LOCKED)
        elif not self.user.check_password(data["current"]):
            self.add_error("current", _("The password is not correct"))
        else:
            throttle.succeeded(name, self.ip)
            if data["current"] == data["password1"]:
                self.add_error("password1", _("Please choose a password different from the current one"))
        return data


class PasswordSetForm(forms.Form):
    def __init__(self, *args, user, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["password1"], self.fields["password2"] = _password_fields()
        self.fields["password1"].label = _("New password")

    def clean(self):
        data = super().clean()
        _check_passwords(self, self.user)
        return data
