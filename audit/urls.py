from django.urls import path

from . import views

app_name = "audit"
urlpatterns = [
    path("verwaltung/pruefprotokoll/", views.audit_list, name="list"),
    path("projekte/<slug:slug>/pruefprotokoll/", views.audit_project, name="project"),
]
