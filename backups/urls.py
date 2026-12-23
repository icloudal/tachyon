from django.urls import path

from backups import views

app_name = "backups"

urlpatterns = [
    path("backups/ziele/neu", views.target_edit, name="target_create"),
    path("backups/ziele/<int:pk>/", views.target_edit, name="target_edit"),
    path("backups/ziele/<int:pk>/loeschen", views.target_delete, name="target_delete"),
    path("backups/ziele/<int:pk>/pruefen", views.target_check, name="target_check"),
    path("backups/ziele/<int:pk>/kopieren", views.target_copy, name="target_copy"),
    path("backups/ziele/<int:pk>/dateien", views.target_files, name="target_files"),
    path("backups/ziele/<int:pk>/dateien/<str:name>/holen", views.target_fetch, name="target_fetch"),
    path("backups/", views.backup_list, name="list"),
    path("backups/erstellen", views.backup_create, name="create"),
    path("backups/<str:name>/download", views.backup_download, name="download"),
    path("backups/<str:name>/loeschen", views.backup_delete, name="delete"),
    path("backups/<str:name>/wiederherstellen", views.backup_restore, name="restore"),
]
