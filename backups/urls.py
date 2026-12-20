from django.urls import path

from backups import views

app_name = "backups"

urlpatterns = [
    path("backups/", views.backup_list, name="list"),
    path("backups/erstellen", views.backup_create, name="create"),
    path("backups/<str:name>/download", views.backup_download, name="download"),
    path("backups/<str:name>/loeschen", views.backup_delete, name="delete"),
    path("backups/<str:name>/wiederherstellen", views.backup_restore, name="restore"),
]
