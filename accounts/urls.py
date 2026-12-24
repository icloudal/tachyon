from django.urls import path

from accounts import admin_views

app_name = "accounts"

urlpatterns = [
    path("users/", admin_views.user_list, name="user_list"),
    path("users/new", admin_views.user_create, name="user_create"),
    path("users/<int:pk>/", admin_views.user_edit, name="user_edit"),
    path("users/<int:pk>/password", admin_views.user_password, name="user_password"),
]
