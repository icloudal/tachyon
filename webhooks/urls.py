from django.urls import path

from . import receive, views

app_name = "webhooks"
urlpatterns = [
    path("hooks/<uuid:uid>", receive.receive, name="receive"),
    path("projekte/<slug:slug>/webhooks/", views.webhook_list, name="list"),
    path("projekte/<slug:slug>/webhooks/neu", views.webhook_edit, name="create"),
    path("projekte/<slug:slug>/webhooks/<int:pk>/bearbeiten", views.webhook_edit, name="edit"),
    path("projekte/<slug:slug>/webhooks/<int:pk>/secret", views.webhook_rotate, name="rotate"),
    path("projekte/<slug:slug>/webhooks/<int:pk>/loeschen", views.webhook_delete, name="delete"),
]
