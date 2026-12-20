from django.urls import path

from repos import views

app_name = "repos"
urlpatterns = [
    path("<slug:slug>/repositories/", views.repo_list, name="list"),
    path("<slug:slug>/repositories/neu", views.repo_edit, name="create"),
    path("<slug:slug>/repositories/<int:pk>/", views.repo_edit, name="edit"),
    path("<slug:slug>/repositories/<int:pk>/loeschen", views.repo_delete, name="delete"),
    path("<slug:slug>/repositories/<int:pk>/testen", views.repo_test, name="test"),
]
