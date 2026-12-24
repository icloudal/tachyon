from django.urls import path

from . import views

app_name = "teams"
urlpatterns = [
    path("admin/teams/", views.team_list, name="list"),
    path("admin/teams/new", views.team_edit, name="create"),
    path("admin/teams/<int:pk>/", views.team_edit, name="edit"),
    path("admin/teams/<int:pk>/delete", views.team_delete, name="delete"),
    path("admin/teams/<int:pk>/members", views.member_add, name="member_add"),
    path("admin/teams/<int:pk>/members/<int:member_pk>/remove", views.member_remove, name="member_remove"),
    path("admin/teams/<int:pk>/projects", views.grant_set, name="grant_set"),
    path("admin/teams/<int:pk>/projects/<int:grant_pk>/remove", views.grant_remove, name="grant_remove"),
]
