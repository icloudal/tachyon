from django.urls import path

from . import views

app_name = "systemconfig"
urlpatterns = [
    path("admin/settings/", views.settings_view, name="settings"),
    path("admin/settings/test-mail", views.smtp_test, name="smtp_test"),
]
