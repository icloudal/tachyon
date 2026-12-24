from django.urls import path

from schedules import views

app_name = "schedules"
urlpatterns = [
    path("<slug:slug>/schedules/", views.schedule_list, name="list"),
    path("<slug:slug>/schedules/week", views.schedule_week, name="week"),
    path("<slug:slug>/schedules/month", views.schedule_month, name="month"),
    path("<slug:slug>/schedules/new", views.schedule_edit, name="create"),
    path("<slug:slug>/schedules/select", views.schedule_bulk, name="bulk"),
    path("<slug:slug>/schedules/preview", views.schedule_preview, name="preview"),
    path("<slug:slug>/schedules/<int:pk>/", views.schedule_edit, name="edit"),
    path("<slug:slug>/schedules/<int:pk>/delete", views.schedule_delete, name="delete"),
    path("<slug:slug>/schedules/windows/new", views.window_edit, name="window_create"),
    path("<slug:slug>/schedules/windows/<int:pk>/", views.window_edit, name="window_edit"),
    path("<slug:slug>/schedules/windows/<int:pk>/delete", views.window_delete, name="window_delete"),
    path("<slug:slug>/drift/", views.drift, name="drift"),
]
