from django.urls import path

from mfa import views

app_name = "mfa"

urlpatterns = [
    path("login/confirm", views.verify, name="verify"),
    path("login/confirm/security-key/options", views.verify_key_options, name="verify_key_options"),
    path("login/confirm/security-key", views.verify_key, name="verify_key"),
    path("account/security/", views.setup, name="setup"),
    path("account/security/password", views.password_change, name="password_change"),
    path("account/security/security-key/options", views.key_options, name="key_options"),
    path("account/security/security-key/register", views.key_register, name="key_register"),
    path("account/security/security-key/<int:pk>/remove", views.key_remove, name="key_remove"),
    path("account/security/otp/setup", views.totp_start, name="totp_start"),
    path("account/security/otp/confirm", views.totp_confirm, name="totp_confirm"),
    path("account/security/otp/remove", views.totp_remove, name="totp_remove"),
    path("account/security/recovery-codes", views.recovery_regenerate, name="recovery_regenerate"),
    path("account/security/recovery-codes/show", views.recovery_show, name="recovery_show"),
    path("account/security/recovery-codes/download", views.recovery_download, name="recovery_download"),
    path("account/security/recovery-codes/saved", views.recovery_ack, name="recovery_ack"),
    path("admin/users/<int:pk>/reset-second-factor", views.admin_reset, name="admin_reset"),
]
