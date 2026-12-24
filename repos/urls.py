from django.urls import path

from repos import views

app_name = "repos"
urlpatterns = [
    path("<slug:slug>/repositories/", views.repo_list, name="list"),
    path("<slug:slug>/repositories/new", views.repo_edit, name="create"),
    path("<slug:slug>/repositories/<int:pk>/", views.repo_edit, name="edit"),
    path("<slug:slug>/repositories/<int:pk>/delete", views.repo_delete, name="delete"),
    path("<slug:slug>/repositories/<int:pk>/test", views.repo_test, name="test"),
    path("<slug:slug>/repositories/<int:pk>/content", views.repo_browse, name="browse"),
    path("<slug:slug>/repositories/<int:pk>/file", views.repo_file, name="file"),
]
