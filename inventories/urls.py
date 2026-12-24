from django.urls import path

from inventories import views

app_name = "inventories"
urlpatterns = [
    path("<slug:slug>/inventories/", views.inventory_list, name="list"),
    path("<slug:slug>/inventories/new", views.inventory_edit, name="create"),
    path("<slug:slug>/inventories/files", views.inventory_files, name="files"),
    path("<slug:slug>/inventories/<int:pk>/", views.inventory_detail, name="detail"),
    path("<slug:slug>/inventories/<int:pk>/edit", views.inventory_edit, name="edit"),
    path("<slug:slug>/inventories/<int:pk>/delete", views.inventory_delete, name="delete"),
    path("<slug:slug>/inventories/<int:pk>/host-keys", views.inventory_keyscan, name="keyscan"),
    path(
        "<slug:slug>/inventories/<int:pk>/host-keys/apply",
        views.inventory_keyscan_apply,
        name="keyscan_apply",
    ),
]
