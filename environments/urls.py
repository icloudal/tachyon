from django.urls import path

from environments import views

app_name = "environments"
urlpatterns = [
    path("<slug:slug>/environments/", views.environment_list, name="list"),
    path("<slug:slug>/environments/new", views.environment_edit, name="create"),
    path("<slug:slug>/environments/<int:pk>/", views.environment_edit, name="edit"),
    path("<slug:slug>/environments/<int:pk>/delete", views.environment_delete, name="delete"),
]
