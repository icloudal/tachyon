from django.urls import path

from accounts import admin_views

app_name = "accounts"

urlpatterns = [
    path("benutzer/", admin_views.user_list, name="user_list"),
    path("benutzer/neu", admin_views.user_create, name="user_create"),
    path("benutzer/<int:pk>/", admin_views.user_edit, name="user_edit"),
    path("benutzer/<int:pk>/passwort", admin_views.user_password, name="user_password"),
]
