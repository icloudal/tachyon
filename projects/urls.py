from django.urls import path

from projects import views

app_name = "projects"
urlpatterns = [
    path("", views.project_list, name="list"),
    path("neu", views.project_create, name="create"),
    path("<slug:slug>/", views.project_detail, name="detail"),
    path("<slug:slug>/bearbeiten", views.project_edit, name="edit"),
    path("<slug:slug>/kopieren", views.copy_items, name="copy"),
    path("<slug:slug>/loeschen", views.project_delete, name="delete"),
    path("<slug:slug>/bild/<slug:key>.png", views.project_image, name="image"),
    path("<slug:slug>/mitglieder", views.members, name="members"),
    path("<slug:slug>/mitglieder/<str:username>/entfernen", views.member_remove, name="member_remove"),
]
