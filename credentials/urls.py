from django.urls import path

from credentials import views

app_name = "credentials"
urlpatterns = [
    path("<slug:slug>/credentials/", views.credential_list, name="list"),
    path("<slug:slug>/credentials/new", views.credential_edit, name="create"),
    path("<slug:slug>/credentials/<int:pk>/", views.credential_edit, name="edit"),
    path("<slug:slug>/credentials/<int:pk>/delete", views.credential_delete, name="delete"),
]
