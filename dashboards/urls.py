from django.urls import path

from dashboards import alerts, jobs, views

app_name = "dashboards"
urlpatterns = [
    path("dashboards/standard", views.standard, name="standard"),
    path("dashboards/new", views.edit, name="create"),
    path("dashboards/load", views.load, name="load"),
    path("dashboards/<int:pk>/rename", views.rename, name="rename"),
    path("dashboards/<int:pk>/export", views.export, name="export"),
    path("dashboards/save", views.save, name="save_new"),
    path("dashboards/widget", views.widget, name="widget"),
    path("dashboards/jobs", jobs.job_list, name="jobs"),
    path("dashboards/csv", views.data_csv, name="csv_standard"),
    path("dashboards/<int:pk>/csv", views.data_csv, name="csv"),
    path("projects/<slug:slug>/alerts/new", alerts.alert_edit, name="alert_create"),
    path("projects/<slug:slug>/alerts/<int:pk>/", alerts.alert_edit, name="alert_edit"),
    path("projects/<slug:slug>/alerts/<int:pk>/delete", alerts.alert_delete, name="alert_delete"),
    path("dashboards/<int:pk>/home", views.set_home, name="set_home"),
    path("dashboards/<int:pk>/", views.show, name="show"),
    path("dashboards/<int:pk>/edit", views.edit, name="edit"),
    path("dashboards/<int:pk>/save", views.save, name="save"),
    path("dashboards/<int:pk>/delete", views.delete, name="delete"),
]
