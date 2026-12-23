from django.urls import path

from . import views

app_name = "workflows"
urlpatterns = [
    path("<slug:slug>/workflows/", views.workflow_list, name="list"),
    path("<slug:slug>/workflows/neu", views.workflow_edit, name="create"),
    path("<slug:slug>/workflows/<int:pk>/bearbeiten", views.workflow_edit, name="edit"),
    path("<slug:slug>/workflows/<int:pk>/loeschen", views.workflow_delete, name="delete"),
    path("<slug:slug>/workflows/<int:pk>/starten", views.workflow_start, name="start"),
    path("<slug:slug>/workflows/<int:pk>/schritte/neu", views.step_add, name="step_add"),
    path("<slug:slug>/workflows/<int:pk>/schritte/<int:step_pk>/verschieben", views.step_move, name="step_move"),
    path("<slug:slug>/workflows/<int:pk>/schritte/<int:step_pk>/bearbeiten", views.step_edit, name="step_edit"),
    path("<slug:slug>/workflows/<int:pk>/schritte/<int:step_pk>/loeschen", views.step_delete, name="step_delete"),
    path("<slug:slug>/workflow-laeufe/<int:pk>/", views.wrun_detail, name="run"),
    path("<slug:slug>/workflow-laeufe/<int:pk>/schritte", views.wrun_steps, name="run_steps"),
    path("<slug:slug>/workflow-laeufe/<int:pk>/schritte/<int:step_pk>/entscheiden", views.step_decide, name="decide"),
    path("<slug:slug>/workflow-laeufe/<int:pk>/abbrechen", views.wrun_cancel, name="cancel"),
]
