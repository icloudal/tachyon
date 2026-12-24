from django.urls import path

from projects import views

app_name = "projects"
urlpatterns = [
    path("", views.project_list, name="list"),
    path("new", views.project_create, name="create"),
    path("<slug:slug>/", views.project_detail, name="detail"),
    path("<slug:slug>/edit", views.project_edit, name="edit"),
    path("<slug:slug>/home", views.home_edit, name="home_edit"),
    path("<slug:slug>/home/reset", views.home_reset, name="home_reset"),
    path("<slug:slug>/copy", views.copy_items, name="copy"),
    path("<slug:slug>/delete", views.project_delete, name="delete"),
    path("<slug:slug>/image/<slug:key>.png", views.project_image, name="image"),
    path("<slug:slug>/members", views.members, name="members"),
    path("<slug:slug>/members/<str:username>/remove", views.member_remove, name="member_remove"),
]
