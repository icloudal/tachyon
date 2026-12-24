from django.urls import path

from . import views

app_name = "workflows"
urlpatterns = [
    path("<slug:slug>/workflows/", views.workflow_list, name="list"),
    path("<slug:slug>/workflows/new", views.workflow_edit, name="create"),
    path("<slug:slug>/workflows/<int:pk>/edit", views.workflow_edit, name="edit"),
    path("<slug:slug>/workflows/<int:pk>/delete", views.workflow_delete, name="delete"),
    path("<slug:slug>/workflows/<int:pk>/start", views.workflow_start, name="start"),
    path("<slug:slug>/workflows/<int:pk>/steps/new", views.step_add, name="step_add"),
    path("<slug:slug>/workflows/<int:pk>/steps/<int:step_pk>/move", views.step_move, name="step_move"),
    path("<slug:slug>/workflows/<int:pk>/steps/<int:step_pk>/edit", views.step_edit, name="step_edit"),
    path("<slug:slug>/workflows/<int:pk>/steps/<int:step_pk>/delete", views.step_delete, name="step_delete"),
    path("<slug:slug>/workflow-runs/<int:pk>/", views.wrun_detail, name="run"),
    path("<slug:slug>/workflow-runs/<int:pk>/steps", views.wrun_steps, name="run_steps"),
    path("<slug:slug>/workflow-runs/<int:pk>/steps/<int:step_pk>/decide", views.step_decide, name="decide"),
    path("<slug:slug>/workflow-runs/<int:pk>/cancel", views.wrun_cancel, name="cancel"),
]
