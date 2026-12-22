from django.urls import path

from components import views

app_name = "components"

urlpatterns = [
    path("komponenten/", views.component_list, name="list"),
    path("komponenten/pruefen", views.component_check, name="check"),
    path("komponenten/gelesen", views.component_seen, name="seen"),
]
