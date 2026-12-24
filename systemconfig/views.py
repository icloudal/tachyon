import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record

from . import runtime
from .forms import GroupForm, changed_keys
from .models import ConfigValue
from .registry import GROUPS, SECRET_KEYS

# Ändern nur kurz nach der Anmeldung mit dem zweiten Faktor: ein offener, unbeaufsichtigter Browser reicht nicht
RECENT_LOGIN = 15 * 60
# Seiten, auf denen eine Einstellungsgruppe eingebettet ist; nach dem Speichern geht es dorthin zurück
BACK_PAGES = {"backups": "backups:list"}


def _admin(request):
    if not request.user.is_superuser:
        raise PermissionDenied


def recent_login(request) -> bool:
    return time.time() - float(request.session.get("auth_at", 0)) < RECENT_LOGIN


@login_required
@require_http_methods(["GET", "POST"])
def settings_view(request):
    _admin(request)
    group = request.POST.get("group", "")
    forms_ = []
    for g, *_rest in GROUPS:
        if g in BACK_PAGES and g != group:
            continue  # steht auf der eigenen Seite, nicht doppelt
        if request.method == "POST" and g == group:
            forms_.append(GroupForm(g, request.POST))
        else:
            forms_.append(GroupForm(g, editable=recent_login(request)))
    if request.method == "POST":
        form = next((f for f in forms_ if f.group == group), None)
        if form is None:
            raise PermissionDenied
        if not recent_login(request):
            messages.error(
                request,
                _("Bitte zuerst neu anmelden: Einstellungen lassen sich nur bis 15 Minuten nach der Anmeldung ändern"),
            )
            return redirect(BACK_PAGES.get(request.POST.get("back"), "systemconfig:settings"))
        if form.is_valid():
            _save(request, form)
            messages.success(request, _("%(group)s gespeichert") % {"group": form.title})
            # Formular auf einer anderen Seite eingebettet (z. B. Backups): dorthin zurück
            if request.POST.get("back") in BACK_PAGES:
                return redirect(BACK_PAGES[request.POST["back"]])
            return redirect(f"{request.path}#g-{group}")
        if request.POST.get("back") in BACK_PAGES:
            for errors in form.errors.values():
                messages.error(request, " ".join(errors))
            return redirect(BACK_PAGES[request.POST["back"]])
    return render(
        request,
        "systemconfig/settings.html",
        {"forms": forms_, "open_group": group, "recent": recent_login(request), "minutes": RECENT_LOGIN // 60},
    )


def _save(request, form):
    before, after = form.stored, form.new_values()
    keys = changed_keys(before, after)
    with transaction.atomic():
        for key in keys:
            if key not in after:
                ConfigValue.objects.filter(key=key).delete()
                continue
            obj = ConfigValue(key=key, updated_by=request.user)
            if key in SECRET_KEYS:
                obj.set_secret(after[key])
            else:
                obj.value = after[key]
            obj.save()
        record(
            "settings.update",
            actor=request.user,
            target=form.group,
            data={"changed": {k: ("***" if k in SECRET_KEYS else after.get(k, "")) for k in keys}},
            request=request,
        )
    runtime.clear()


@login_required
@require_POST
def smtp_test(request):
    """Test-Mail an die eigene Adresse, mit den gespeicherten Werten"""
    _admin(request)
    from django.core.mail import send_mail

    from notifications.service import smtp_connection

    smtp = runtime.get().smtp
    if not smtp["host"]:
        messages.error(request, _("Zuerst einen SMTP-Server eintragen und speichern"))
    elif not request.user.email:
        messages.error(request, _("Dein Konto hat keine E-Mail-Adresse"))
    else:
        try:
            send_mail(
                _("Tachyon: Test-Mail"),
                _("Der E-Mail-Versand ist richtig eingerichtet."),
                smtp["from"],
                [request.user.email],
                connection=smtp_connection(smtp),
            )
        except Exception as exc:  # noqa: BLE001  Meldung für die Person, ohne Geheimnisse
            messages.error(request, f"SMTP: {type(exc).__name__}: {exc}"[:300])
        else:
            messages.success(request, _("Test-Mail an %(to)s gesendet") % {"to": request.user.email})
    return redirect(reverse("systemconfig:settings") + "#g-smtp")
