from django.urls import path

from projects import views

app_name = "projects"
urlpatterns = [
    path("", views.project_list, name="list"),
    path("neu", views.project_create, name="create"),
    path("<slug:slug>/", views.project_detail, name="detail"),
    path("<slug:slug>/bearbeiten", views.project_edit, name="edit"),
    path("<slug:slug>/loeschen", views.project_delete, name="delete"),
    path("<slug:slug>/mitglieder", views.member_set, name="members"),
    path("<slug:slug>/mitglieder/<str:username>/entfernen", views.member_remove, name="member_remove"),
]
