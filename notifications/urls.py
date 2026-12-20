from django.urls import path

from notifications import views

app_name = "notifications"
urlpatterns = [
    path("<slug:slug>/benachrichtigungen/", views.channel_list, name="list"),
    path("<slug:slug>/benachrichtigungen/neu", views.channel_edit, name="create"),
    path("<slug:slug>/benachrichtigungen/<int:pk>/", views.channel_edit, name="edit"),
    path("<slug:slug>/benachrichtigungen/<int:pk>/loeschen", views.channel_delete, name="delete"),
    path("<slug:slug>/benachrichtigungen/<int:pk>/test", views.channel_test, name="test"),
]
