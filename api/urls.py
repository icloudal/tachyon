from django.urls import path

from api import token_views, views

app_name = "api"
urlpatterns = [
    path("api/v1/me", views.me, name="me"),
    path("api/v1/projects", views.projects, name="projects"),
    path("api/v1/projects/<slug:slug>/templates", views.templates, name="templates"),
    path("api/v1/projects/<slug:slug>/templates/<int:pk>/runs", views.start, name="start"),
    path("api/v1/projects/<slug:slug>/runs", views.runs, name="runs"),
    path("api/v1/projects/<slug:slug>/runs/<int:pk>", views.run_detail, name="run"),
    path("api/v1/projects/<slug:slug>/runs/<int:pk>/output", views.run_output, name="output"),
    path("api/v1/projects/<slug:slug>/hosts", views.hosts, name="hosts"),
    path("api/v1/projects/<slug:slug>/host-facts", views.host_facts, name="host_facts"),
    path("api/v1/projects/<slug:slug>/workflows", views.workflows, name="workflows"),
    path("api/v1/projects/<slug:slug>/workflows/<int:pk>/runs", views.workflow_start, name="workflow_start"),
    path("api/v1/projects/<slug:slug>/workflow-runs/<int:pk>", views.workflow_run, name="workflow_run"),
    path("api/v1/projects/<slug:slug>/runs/<int:pk>/cancel", views.run_cancel, name="cancel"),
    path("account/api-tokens/", token_views.tokens, name="tokens"),
    path("account/api-tokens/<int:pk>/revoke", token_views.token_revoke, name="token_revoke"),
]
