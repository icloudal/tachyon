from django.urls import path

from sso import views

app_name = "sso"
urlpatterns = [
    path("login/oidc", views.oidc_login, name="oidc_login"),
    path("login/oidc/callback", views.oidc_callback, name="oidc_callback"),
]
