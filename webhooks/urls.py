from django.urls import path

from . import receive, views

app_name = "webhooks"
urlpatterns = [
    path("hooks/<uuid:uid>", receive.receive, name="receive"),
    path("projects/<slug:slug>/webhooks/", views.webhook_list, name="list"),
    path("projects/<slug:slug>/webhooks/new", views.webhook_edit, name="create"),
    path("projects/<slug:slug>/webhooks/<int:pk>/edit", views.webhook_edit, name="edit"),
    path("projects/<slug:slug>/webhooks/<int:pk>/secret", views.webhook_rotate, name="rotate"),
    path("projects/<slug:slug>/webhooks/<int:pk>/delete", views.webhook_delete, name="delete"),
]
