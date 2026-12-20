from django.urls import path

from credentials import views

app_name = "credentials"
urlpatterns = [
    path("<slug:slug>/zugangsdaten/", views.credential_list, name="list"),
    path("<slug:slug>/zugangsdaten/neu", views.credential_edit, name="create"),
    path("<slug:slug>/zugangsdaten/<int:pk>/", views.credential_edit, name="edit"),
    path("<slug:slug>/zugangsdaten/<int:pk>/loeschen", views.credential_delete, name="delete"),
]
