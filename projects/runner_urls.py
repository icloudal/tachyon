from django.urls import path

from projects import runner_views as views

app_name = "runnerprofiles"
urlpatterns = [
    path("runner-profiles/", views.profile_list, name="list"),
    path("runner-profiles/new", views.profile_edit, name="create"),
    path("runner-profiles/<int:pk>/", views.profile_edit, name="edit"),
    path("runner-profiles/<int:pk>/delete", views.profile_delete, name="delete"),
]
