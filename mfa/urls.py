from django.urls import path

from mfa import views

app_name = "mfa"

urlpatterns = [
    path("anmelden/bestaetigen", views.verify, name="verify"),
    path("anmelden/bestaetigen/security-key/optionen", views.verify_key_options, name="verify_key_options"),
    path("anmelden/bestaetigen/security-key", views.verify_key, name="verify_key"),
    path("konto/sicherheit/", views.setup, name="setup"),
    path("konto/sicherheit/passwort", views.password_change, name="password_change"),
    path("konto/sicherheit/security-key/optionen", views.key_options, name="key_options"),
    path("konto/sicherheit/security-key/registrieren", views.key_register, name="key_register"),
    path("konto/sicherheit/security-key/<int:pk>/entfernen", views.key_remove, name="key_remove"),
    path("konto/sicherheit/otp/einrichten", views.totp_start, name="totp_start"),
    path("konto/sicherheit/otp/bestaetigen", views.totp_confirm, name="totp_confirm"),
    path("konto/sicherheit/otp/entfernen", views.totp_remove, name="totp_remove"),
    path("konto/sicherheit/wiederherstellungscodes", views.recovery_regenerate, name="recovery_regenerate"),
    path("konto/sicherheit/wiederherstellungscodes/anzeigen", views.recovery_show, name="recovery_show"),
    path("konto/sicherheit/wiederherstellungscodes/herunterladen", views.recovery_download, name="recovery_download"),
    path("konto/sicherheit/wiederherstellungscodes/gespeichert", views.recovery_ack, name="recovery_ack"),
    path("verwaltung/benutzer/<int:pk>/zweiter-faktor-zuruecksetzen", views.admin_reset, name="admin_reset"),
]
