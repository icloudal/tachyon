from django.urls import path

from secretstores import views

app_name = "secretstores"
urlpatterns = [
    path("secret-stores/", views.store_list, name="list"),
    path("secret-stores/neu", views.store_edit, name="create"),
    path("secret-stores/<int:pk>/", views.store_edit, name="edit"),
    path("secret-stores/<int:pk>/loeschen", views.store_delete, name="delete"),
    path("secret-stores/<int:pk>/pruefen", views.store_check, name="check"),
]
