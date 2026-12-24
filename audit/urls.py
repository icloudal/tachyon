from django.urls import path

from . import views

app_name = "audit"
urlpatterns = [
    path("admin/audit-log/", views.audit_list, name="list"),
    path("projects/<slug:slug>/audit-log/", views.audit_project, name="project"),
]
