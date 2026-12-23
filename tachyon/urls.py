from django.templatetags.static import static
from django.urls import include, path
from django.views.generic import RedirectView

from accounts.language import set_language
from accounts.views import TachyonLoginView, TachyonLogoutView
from dashboards import views as dashboard_views
from playbooks import callback as playbook_callback
from runs import bulk
from tachyon.health import healthz
from tachyon.metrics import metrics
from ui import nav
from ui import views as ui_views

urlpatterns = [
    path("", dashboard_views.home, name="home"),
    path("info", ui_views.info, name="info"),
    path("pruefen/yaml", ui_views.yaml_check, name="yaml_check"),
    path("callback/<uuid:uid>", playbook_callback.callback, name="callback"),
    path("erste-schritte/ausblenden", ui_views.onboarding_hide, name="onboarding_hide"),
    path("navigation/anheften", nav.pin, name="nav_pin"),
    path("navigation/gruppe", nav.group, name="nav_group"),
    path("hilfe", ui_views.help_page, name="help"),
    path("suche", ui_views.search_page, name="search"),
    path("jobs/auswahl", bulk.jobs, name="jobs_bulk"),
    path("healthz", healthz, name="healthz"),
    path("metrics", metrics, name="metrics"),
    path("sprache", set_language, name="set_language"),
    path("favicon.ico", RedirectView.as_view(url=static("brand/favicon.ico"), permanent=True)),
    path("anmelden", TachyonLoginView.as_view(), name="login"),
    path("abmelden", TachyonLogoutView.as_view(), name="logout"),
    path("", include("dashboards.urls")),
    path("", include("sso.urls")),
    path("", include("mfa.urls")),
    path("", include("api.urls")),
    path("", include("audit.urls")),
    path("", include("systemconfig.urls")),
    path("", include("webhooks.urls")),
    path("", include("teams.urls")),
    path("verwaltung/", include("accounts.urls")),
    path("verwaltung/", include("backups.urls")),
    path("verwaltung/", include("credentials.type_urls")),
    path("verwaltung/", include("projects.runner_urls")),
    path("verwaltung/", include("secretstores.urls")),
    path("verwaltung/", include("components.urls")),
    path("projekte/", include("projects.urls")),
    path("projekte/", include("credentials.urls")),
    path("projekte/", include("repos.urls")),
    path("projekte/", include("inventories.urls")),
    path("projekte/", include("environments.urls")),
    path("projekte/", include("board.urls")),
    path("projekte/", include("schedules.urls")),
    path("projekte/", include("notifications.urls")),
    path("projekte/", include("playbooks.urls")),
    path("projekte/", include("runs.urls")),
    path("projekte/", include("hosts.urls")),
    path("projekte/", include("workflows.urls")),
]

handler400 = "ui.errors.bad_request"
handler403 = "ui.errors.forbidden"
handler404 = "ui.errors.not_found"
handler500 = "ui.errors.server_error"
