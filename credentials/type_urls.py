from django.urls import path

from credentials import views

app_name = "credtypes"
urlpatterns = [
    path("credential-typen/", views.type_list, name="list"),
    path("credential-typen/neu", views.type_edit, name="create"),
    path("credential-typen/<int:pk>/", views.type_edit, name="edit"),
    path("credential-typen/<int:pk>/loeschen", views.type_delete, name="delete"),
]
