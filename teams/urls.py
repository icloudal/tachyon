from django.urls import path

from . import views

app_name = "teams"
urlpatterns = [
    path("verwaltung/teams/", views.team_list, name="list"),
    path("verwaltung/teams/neu", views.team_edit, name="create"),
    path("verwaltung/teams/<int:pk>/", views.team_edit, name="edit"),
    path("verwaltung/teams/<int:pk>/loeschen", views.team_delete, name="delete"),
    path("verwaltung/teams/<int:pk>/mitglieder", views.member_add, name="member_add"),
    path("verwaltung/teams/<int:pk>/mitglieder/<int:member_pk>/entfernen", views.member_remove, name="member_remove"),
    path("verwaltung/teams/<int:pk>/projekte", views.grant_set, name="grant_set"),
    path("verwaltung/teams/<int:pk>/projekte/<int:grant_pk>/entfernen", views.grant_remove, name="grant_remove"),
]
