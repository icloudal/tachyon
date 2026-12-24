from django.urls import path

from schedules import views

app_name = "schedules"
urlpatterns = [
    path("<slug:slug>/zeitplaene/", views.schedule_list, name="list"),
    path("<slug:slug>/zeitplaene/woche", views.schedule_week, name="week"),
    path("<slug:slug>/zeitplaene/monat", views.schedule_month, name="month"),
    path("<slug:slug>/zeitplaene/neu", views.schedule_edit, name="create"),
    path("<slug:slug>/zeitplaene/auswahl", views.schedule_bulk, name="bulk"),
    path("<slug:slug>/zeitplaene/vorschau", views.schedule_preview, name="preview"),
    path("<slug:slug>/zeitplaene/<int:pk>/", views.schedule_edit, name="edit"),
    path("<slug:slug>/zeitplaene/<int:pk>/loeschen", views.schedule_delete, name="delete"),
    path("<slug:slug>/zeitplaene/fenster/neu", views.window_edit, name="window_create"),
    path("<slug:slug>/zeitplaene/fenster/<int:pk>/", views.window_edit, name="window_edit"),
    path("<slug:slug>/zeitplaene/fenster/<int:pk>/loeschen", views.window_delete, name="window_delete"),
    path("<slug:slug>/drift/", views.drift, name="drift"),
]
