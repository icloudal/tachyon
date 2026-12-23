from django.urls import path

from inventories import views

app_name = "inventories"
urlpatterns = [
    path("<slug:slug>/inventare/", views.inventory_list, name="list"),
    path("<slug:slug>/inventare/neu", views.inventory_edit, name="create"),
    path("<slug:slug>/inventare/dateien", views.inventory_files, name="files"),
    path("<slug:slug>/inventare/<int:pk>/", views.inventory_detail, name="detail"),
    path("<slug:slug>/inventare/<int:pk>/bearbeiten", views.inventory_edit, name="edit"),
    path("<slug:slug>/inventare/<int:pk>/loeschen", views.inventory_delete, name="delete"),
    path("<slug:slug>/inventare/<int:pk>/host-schluessel", views.inventory_keyscan, name="keyscan"),
    path(
        "<slug:slug>/inventare/<int:pk>/host-schluessel/uebernehmen",
        views.inventory_keyscan_apply,
        name="keyscan_apply",
    ),
]
