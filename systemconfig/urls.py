from django.urls import path

from . import views

app_name = "systemconfig"
urlpatterns = [
    path("verwaltung/einstellungen/", views.settings_view, name="settings"),
    path("verwaltung/einstellungen/test-mail", views.smtp_test, name="smtp_test"),
]
