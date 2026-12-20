from django.urls import path

from schedules import views

app_name = "schedules"
urlpatterns = [
    path("<slug:slug>/zeitplaene/", views.schedule_list, name="list"),
    path("<slug:slug>/zeitplaene/neu", views.schedule_edit, name="create"),
    path("<slug:slug>/zeitplaene/<int:pk>/", views.schedule_edit, name="edit"),
    path("<slug:slug>/zeitplaene/<int:pk>/loeschen", views.schedule_delete, name="delete"),
    path("<slug:slug>/drift/", views.drift, name="drift"),
]
