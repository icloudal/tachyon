"""Benutzerverwaltung, nur für Administratoren (alle anderen sehen 404)"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Exists, OuterRef
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from accounts.forms import PasswordSetForm, UserCreateForm, UserEditForm
from accounts.fresh import fresh_login, lock
from audit.record import record
from mfa import service as mfa_service
from mfa.models import SecurityKey, TotpDevice
from sso.models import ExternalIdentity

ROLE_FIELDS = ("is_active", "is_superuser", "is_staff", "display_name", "email")


def admin_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_active and request.user.is_superuser):
            raise Http404
        return view(request, *args, **kwargs)

    return wrapper


@admin_required
@require_http_methods(["GET"])
def user_list(request):
    confirmed = TotpDevice.objects.filter(user=OuterRef("pk"), confirmed_at__isnull=False)
    users = (
        get_user_model()
        .objects.annotate(
            project_count=Count("memberships", distinct=True),
            has_totp=Exists(confirmed),
            has_key=Exists(SecurityKey.objects.filter(user=OuterRef("pk"))),
            has_sso=Exists(ExternalIdentity.objects.filter(user=OuterRef("pk"), provider="oidc")),
        )
        .order_by("username")
    )
    return render(request, "accounts/user_list.html", {"users": users})


@admin_required
@fresh_login("accounts:user_create")
@require_http_methods(["GET", "POST"])
def user_create(request):
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            record(
                "user.create",
                actor=request.user,
                target=user.get_username(),
                data={"admin": user.is_superuser, "can_create_projects": user.is_staff},
                request=request,
            )
        messages.success(request, _("Benutzer %(name)s angelegt") % {"name": user.get_username()})
        return redirect("accounts:user_list")
    lock(request, form)
    return render(request, "accounts/user_edit.html", {"form": form, "target": None})


def _edit_page(request, target, form=None, password_form=None, status=200):
    form = form or UserEditForm(instance=target, acting_user=request.user)
    password_form = password_form or PasswordSetForm(user=target)
    lock(request, form, password_form)
    return render(
        request,
        "accounts/user_edit.html",
        {
            "target": target,
            "form": form,
            "password_form": password_form,
            "memberships": target.memberships.select_related("project").order_by("project__name"),
            "mfa": mfa_service.status(target),
        },
        status=status,
    )


@admin_required
@fresh_login("accounts:user_edit", keep=("pk",))
@require_http_methods(["GET", "POST"])
def user_edit(request, pk):
    target = get_object_or_404(get_user_model(), pk=pk)
    if request.method == "GET":
        return _edit_page(request, target)
    before = {f: getattr(target, f) for f in ROLE_FIELDS}
    form = UserEditForm(request.POST, instance=target, acting_user=request.user)
    if not form.is_valid():
        return _edit_page(request, target, form=form)
    with transaction.atomic():
        user = form.save()
        changed = sorted(f for f in ROLE_FIELDS if getattr(user, f) != before[f])
        record(
            "user.update", actor=request.user, target=user.get_username(), data={"changed": changed}, request=request
        )
    messages.success(request, _("Benutzer %(name)s gespeichert") % {"name": user.get_username()})
    return redirect("accounts:user_list")


@admin_required
@fresh_login("accounts:user_edit", keep=("pk",))
@require_POST
def user_password(request, pk):
    target = get_object_or_404(get_user_model(), pk=pk)
    form = PasswordSetForm(request.POST, user=target)
    if not form.is_valid():
        return _edit_page(request, target, password_form=form)
    with transaction.atomic():
        target.set_password(form.cleaned_data["password1"])
        target.save(update_fields=["password"])
        record("user.password_reset", actor=request.user, target=target.get_username(), request=request)
    if target.pk == request.user.pk:
        update_session_auth_hash(request, target)
    messages.success(
        request,
        _("Passwort von %(user)s neu gesetzt, bestehende Anmeldungen sind abgemeldet")
        % {"user": target.get_username()},
    )
    return redirect("accounts:user_edit", pk=target.pk)
