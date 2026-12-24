from django.urls import path

from backups import views

app_name = "backups"

urlpatterns = [
    path("backups/targets/new", views.target_edit, name="target_create"),
    path("backups/targets/<int:pk>/", views.target_edit, name="target_edit"),
    path("backups/targets/<int:pk>/delete", views.target_delete, name="target_delete"),
    path("backups/targets/<int:pk>/check", views.target_check, name="target_check"),
    path("backups/targets/<int:pk>/copy", views.target_copy, name="target_copy"),
    path("backups/targets/<int:pk>/files", views.target_files, name="target_files"),
    path("backups/targets/<int:pk>/files/<str:name>/fetch", views.target_fetch, name="target_fetch"),
    path("backups/", views.backup_list, name="list"),
    path("backups/create", views.backup_create, name="create"),
    path("backups/<str:name>/download", views.backup_download, name="download"),
    path("backups/<str:name>/delete", views.backup_delete, name="delete"),
    path("backups/<str:name>/restore", views.backup_restore, name="restore"),
]
