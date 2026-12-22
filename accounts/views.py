from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import redirect

from accounts.forms import LoginForm


class TachyonLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from systemconfig.runtime import get

        cfg = get().oidc
        ctx["oidc_name"] = cfg["name"] if cfg else ""
        ctx["sso_error"] = self.request.session.pop("sso_error", "")
        ldap = get().ldap
        ctx["ldap_name"] = ldap["name"] if ldap else ""
        from accounts.client_ip import client_ip

        # Eigene Adresse anzeigen (hinter Traefik die echte Client-IP): zeigt, von wo die Anmeldung kommt
        ctx["client_ip"] = client_ip(self.request)
        # Servername ohne Port: der Port verrät nichts Nützliches für die Person, aber etwas über den Aufbau
        import re

        ctx["server_name"] = re.sub(r":\d+$", "", self.request.get_host())
        return ctx

    def form_valid(self, form):
        from mfa import service, views

        user = form.get_user()
        if service.has_factor(user):
            # Passwort stimmt, angemeldet wird erst nach dem zweiten Faktor
            views.start_pending(self.request, user, self.get_redirect_url())
            return redirect("mfa:verify")
        return super().form_valid(form)


class TachyonLogoutView(LogoutView):
    http_method_names = ["post", "options"]
