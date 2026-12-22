from django.urls import path

from projects import runner_views as views

app_name = "runnerprofiles"
urlpatterns = [
    path("runner-profile/", views.profile_list, name="list"),
    path("runner-profile/neu", views.profile_edit, name="create"),
    path("runner-profile/<int:pk>/", views.profile_edit, name="edit"),
    path("runner-profile/<int:pk>/loeschen", views.profile_delete, name="delete"),
]
