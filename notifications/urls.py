from django.urls import path

from notifications import views

app_name = "notifications"
urlpatterns = [
    path("<slug:slug>/notifications/", views.channel_list, name="list"),
    path("<slug:slug>/notifications/new", views.channel_edit, name="create"),
    path("<slug:slug>/notifications/<int:pk>/", views.channel_edit, name="edit"),
    path("<slug:slug>/notifications/<int:pk>/delete", views.channel_delete, name="delete"),
    path("<slug:slug>/notifications/<int:pk>/test", views.channel_test, name="test"),
]
