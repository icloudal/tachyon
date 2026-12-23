from django.urls import path

from playbooks import views

app_name = "playbooks"
urlpatterns = [
    path("<slug:slug>/vorlagen/", views.template_list, name="list"),
    path("<slug:slug>/vorlagen/export", views.template_export, name="export"),
    path("<slug:slug>/vorlagen/import", views.template_import, name="import"),
    path("<slug:slug>/vorlagen/neu", views.template_edit, name="create"),
    path("<slug:slug>/vorlagen/rollen", views.template_roles, name="roles"),
    path("<slug:slug>/vorlagen/<int:pk>/callback", views.template_callback, name="callback"),
    path("<slug:slug>/vorlagen/<int:pk>/", views.template_edit, name="edit"),
    path("<slug:slug>/vorlagen/<int:pk>/loeschen", views.template_delete, name="delete"),
    path("<slug:slug>/vorlagen/<int:pk>/kopieren", views.template_copy, name="copy"),
]
