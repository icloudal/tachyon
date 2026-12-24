from django.urls import path

from credentials import views

app_name = "credtypes"
urlpatterns = [
    path("credential-types/", views.type_list, name="list"),
    path("credential-types/new", views.type_edit, name="create"),
    path("credential-types/<int:pk>/", views.type_edit, name="edit"),
    path("credential-types/<int:pk>/delete", views.type_delete, name="delete"),
]
