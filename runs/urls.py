from django.urls import path

from runs import adhoc, compare, lint, listing, views

app_name = "runs"
urlpatterns = [
    path("<slug:slug>/laeufe/gelesen", views.failed_seen, name="failed_seen"),
    path("<slug:slug>/vorlagen/<int:pk>/starten", views.run_start, name="start"),
    path("<slug:slug>/vorlagen/<int:pk>/start-formular", views.run_launch, name="launch"),
    path("<slug:slug>/laeufe/", listing.run_list, name="list"),
    path("<slug:slug>/laeufe/filter", listing.filter_save, name="filter_save"),
    path("<slug:slug>/laeufe/filter/<int:pk>/loeschen", listing.filter_delete, name="filter_delete"),
    path("<slug:slug>/repositories/<int:pk>/lint", lint.lint_view, name="lint"),
    path("<slug:slug>/laeufe/<int:pk>/vergleich", compare.compare_view, name="compare"),
    path("<slug:slug>/laeufe/<int:pk>/tasks", views.run_tasks, name="tasks"),
    path("<slug:slug>/ad-hoc/", adhoc.adhoc_view, name="adhoc"),
    path("<slug:slug>/laeufe/<int:pk>/", views.run_detail, name="detail"),
    path("<slug:slug>/laeufe/<int:pk>/zeilen", views.run_lines, name="lines"),
    path("<slug:slug>/laeufe/<int:pk>/output.txt", views.run_download, name="download"),
    path("<slug:slug>/laeufe/<int:pk>/status", views.run_status, name="status"),
    path("<slug:slug>/laeufe/<int:pk>/abbrechen", views.run_cancel, name="cancel"),
    path("<slug:slug>/laeufe/<int:pk>/wiederholen", views.run_rerun, name="rerun"),
]
