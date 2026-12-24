from django.urls import path

from components import views

app_name = "components"

urlpatterns = [
    path("components/", views.component_list, name="list"),
    path("components/check", views.component_check, name="check"),
    path("components/read", views.component_seen, name="seen"),
]
