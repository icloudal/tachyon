from django.urls import path

from sso import views

app_name = "sso"
urlpatterns = [
    path("anmelden/oidc", views.oidc_login, name="oidc_login"),
    path("anmelden/oidc/callback", views.oidc_callback, name="oidc_callback"),
]
