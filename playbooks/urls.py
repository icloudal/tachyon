from django.urls import path

from playbooks import views

app_name = "playbooks"
urlpatterns = [
    path("<slug:slug>/templates/", views.template_list, name="list"),
    path("<slug:slug>/templates/export", views.template_export, name="export"),
    path("<slug:slug>/templates/import", views.template_import, name="import"),
    path("<slug:slug>/templates/new", views.template_edit, name="create"),
    path("<slug:slug>/templates/roles", views.template_roles, name="roles"),
    path("<slug:slug>/templates/<int:pk>/callback", views.template_callback, name="callback"),
    path("<slug:slug>/templates/<int:pk>/", views.template_edit, name="edit"),
    path("<slug:slug>/templates/<int:pk>/delete", views.template_delete, name="delete"),
    path("<slug:slug>/templates/<int:pk>/copy", views.template_copy, name="copy"),
]
