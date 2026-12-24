from django.apps import AppConfig


class SystemConfigConfig(AppConfig):
    name = "systemconfig"
    verbose_name = "Einstellungen"

    def ready(self):
        import time

        from django.contrib.auth.signals import user_logged_in

        from accounts.fresh import AUTH_AT

        def remember_login(sender, request, user, **kwargs):
            # Zeitpunkt der Anmeldung (nach dem zweiten Faktor): Einstellungen ändern nur kurz danach
            if request is not None and hasattr(request, "session"):
                request.session[AUTH_AT] = time.time()

        user_logged_in.connect(remember_login, weak=False, dispatch_uid="systemconfig.remember_login")

        from django.core.signals import setting_changed

        from . import runtime

        setting_changed.connect(lambda **kw: runtime.clear(), weak=False, dispatch_uid="systemconfig.clear")
