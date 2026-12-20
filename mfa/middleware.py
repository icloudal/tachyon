from django.conf import settings
from django.shortcuts import redirect

from mfa import service

# Ohne eingerichteten zweiten Faktor nur Einrichtung, Abmelden und Technik erreichbar
ALLOWED = {
    ("mfa", "setup"),
    ("mfa", "totp_start"),
    ("mfa", "totp_confirm"),
    ("mfa", "verify"),
    ("mfa", "verify_key_options"),
    ("mfa", "verify_key"),
    ("mfa", "key_options"),
    ("mfa", "key_register"),
    ("", "login"),
    ("", "logout"),
    ("", "healthz"),
    ("", "set_language"),
    ("sso", "oidc_login"),
    ("sso", "oidc_callback"),
}


# Solange neue Wiederherstellungscodes nicht gespeichert sind, nur diese Seiten
CODES_ALLOWED = {
    ("mfa", "recovery_show"),
    ("mfa", "recovery_download"),
    ("mfa", "recovery_ack"),
    ("", "logout"),
    ("", "healthz"),
    ("", "set_language"),
}


class RequireSecondFactorMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        # REST-API: nur Bearer-Tokens, die Sitzung zählt dort nicht (siehe api/views.py)
        if request.path.startswith("/api/"):
            return None
        if not request.user.is_authenticated:
            return None
        match = request.resolver_match
        key = (match.namespace, match.url_name) if match is not None else None
        if request.session.get("mfa_codes"):
            if key in CODES_ALLOWED or request.path == "/favicon.ico":
                return None
            return redirect("mfa:recovery_show")
        if not settings.TACHYON_MFA_REQUIRED:
            return None
        # Über OIDC angemeldet: den zweiten Faktor verlangt der Anbieter
        if request.session.get("auth_via") == "oidc":
            return None
        if key in ALLOWED:
            return None
        if request.path == "/favicon.ico" or service.has_factor(request.user):
            return None
        return redirect("mfa:setup")
