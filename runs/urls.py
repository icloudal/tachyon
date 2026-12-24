from django.urls import path

from runs import adhoc, compare, lint, listing, views

app_name = "runs"
urlpatterns = [
    path("<slug:slug>/jobs/read", views.failed_seen, name="failed_seen"),
    path("<slug:slug>/templates/<int:pk>/start", views.run_start, name="start"),
    path("<slug:slug>/templates/<int:pk>/start-form", views.run_launch, name="launch"),
    path("<slug:slug>/jobs/", listing.run_list, name="list"),
    path("<slug:slug>/jobs/filter", listing.filter_save, name="filter_save"),
    path("<slug:slug>/jobs/filter/<int:pk>/delete", listing.filter_delete, name="filter_delete"),
    path("<slug:slug>/repositories/<int:pk>/lint", lint.lint_view, name="lint"),
    path("<slug:slug>/jobs/<int:pk>/compare", compare.compare_view, name="compare"),
    path("<slug:slug>/jobs/<int:pk>/tasks", views.run_tasks, name="tasks"),
    path("<slug:slug>/ad-hoc/", adhoc.adhoc_view, name="adhoc"),
    path("<slug:slug>/jobs/<int:pk>/", views.run_detail, name="detail"),
    path("<slug:slug>/jobs/<int:pk>/lines", views.run_lines, name="lines"),
    path("<slug:slug>/jobs/<int:pk>/output.txt", views.run_download, name="download"),
    path("<slug:slug>/jobs/<int:pk>/status", views.run_status, name="status"),
    path("<slug:slug>/jobs/<int:pk>/cancel", views.run_cancel, name="cancel"),
    path("<slug:slug>/jobs/<int:pk>/rerun", views.run_rerun, name="rerun"),
]
