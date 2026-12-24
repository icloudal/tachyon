"""API-Tokens verwalten (Oberfläche, mit Anmeldung und zweitem Faktor)"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.fresh import fresh_login, lock
from api.forms import TokenForm
from api.models import ApiToken
from audit.record import record

MAX_TOKENS = 20


@never_cache
@login_required
@fresh_login("api:tokens")
@require_http_methods(["GET", "POST"])
def tokens(request):
    form = TokenForm(request.POST or None)
    new_token = None
    active = request.user.api_tokens.filter(revoked_at__isnull=True)
    if request.method == "POST" and form.is_valid():
        if active.count() >= MAX_TOKENS:
            messages.error(request, _("Höchstens %(n)s aktive Tokens pro Benutzer") % {"n": MAX_TOKENS})
        else:
            days = int(form.cleaned_data["days"]) or None
            obj, new_token = ApiToken.issue(
                request.user,
                name=form.cleaned_data["name"].strip(),
                days=days,
                read_only=form.cleaned_data["read_only"],
            )
            record(
                "api_token.create",
                actor=request.user,
                target=obj.name,
                data={"prefix": obj.prefix, "read_only": obj.read_only, "days": days},
                request=request,
            )
            form = TokenForm()
    lock(request, form)
    return render(
        request,
        "api/tokens.html",
        {"form": form, "new_token": new_token, "tokens": request.user.api_tokens.all()[:50]},
    )


@login_required
@require_POST
def token_revoke(request, pk):
    obj = get_object_or_404(ApiToken, pk=pk, user=request.user)
    obj.revoke()
    record("api_token.revoke", actor=request.user, target=obj.name, data={"prefix": obj.prefix}, request=request)
    messages.success(request, _("Token «%(name)s» widerrufen") % {"name": obj.name})
    return redirect("api:tokens")
