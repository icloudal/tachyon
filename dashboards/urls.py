from django.urls import path

from dashboards import alerts, jobs, views

app_name = "dashboards"
urlpatterns = [
    path("dashboards/standard", views.standard, name="standard"),
    path("dashboards/neu", views.edit, name="create"),
    path("dashboards/laden", views.load, name="load"),
    path("dashboards/<int:pk>/umbenennen", views.rename, name="rename"),
    path("dashboards/<int:pk>/export", views.export, name="export"),
    path("dashboards/speichern", views.save, name="save_new"),
    path("dashboards/widget", views.widget, name="widget"),
    path("dashboards/jobs", jobs.job_list, name="jobs"),
    path("dashboards/csv", views.data_csv, name="csv_standard"),
    path("dashboards/<int:pk>/csv", views.data_csv, name="csv"),
    path("projekte/<slug:slug>/alarme/neu", alerts.alert_edit, name="alert_create"),
    path("projekte/<slug:slug>/alarme/<int:pk>/", alerts.alert_edit, name="alert_edit"),
    path("projekte/<slug:slug>/alarme/<int:pk>/loeschen", alerts.alert_delete, name="alert_delete"),
    path("dashboards/<int:pk>/startseite", views.set_home, name="set_home"),
    path("dashboards/<int:pk>/", views.show, name="show"),
    path("dashboards/<int:pk>/bearbeiten", views.edit, name="edit"),
    path("dashboards/<int:pk>/speichern", views.save, name="save"),
    path("dashboards/<int:pk>/loeschen", views.delete, name="delete"),
]
