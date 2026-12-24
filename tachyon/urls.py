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
    path("check/yaml", ui_views.yaml_check, name="yaml_check"),
    path("callback/<uuid:uid>", playbook_callback.callback, name="callback"),
    path("first-steps/hide", ui_views.onboarding_hide, name="onboarding_hide"),
    path("navigation/pin", nav.pin, name="nav_pin"),
    path("help", ui_views.help_page, name="help"),
    path("search", ui_views.search_page, name="search"),
    path("jobs/select", bulk.jobs, name="jobs_bulk"),
    path("healthz", healthz, name="healthz"),
    path("metrics", metrics, name="metrics"),
    path("language", set_language, name="set_language"),
    path("favicon.ico", RedirectView.as_view(url=static("brand/favicon.ico"), permanent=True)),
    path("login", TachyonLoginView.as_view(), name="login"),
    path("logout", TachyonLogoutView.as_view(), name="logout"),
    path("", include("dashboards.urls")),
    path("", include("sso.urls")),
    path("", include("mfa.urls")),
    path("", include("api.urls")),
    path("", include("audit.urls")),
    path("", include("systemconfig.urls")),
    path("", include("webhooks.urls")),
    path("", include("teams.urls")),
    path("admin/", include("accounts.urls")),
    path("admin/", include("backups.urls")),
    path("admin/", include("credentials.type_urls")),
    path("admin/", include("projects.runner_urls")),
    path("admin/", include("secretstores.urls")),
    path("admin/", include("components.urls")),
    path("projects/", include("projects.urls")),
    path("projects/", include("credentials.urls")),
    path("projects/", include("repos.urls")),
    path("projects/", include("inventories.urls")),
    path("projects/", include("environments.urls")),
    path("projects/", include("board.urls")),
    path("projects/", include("schedules.urls")),
    path("projects/", include("notifications.urls")),
    path("projects/", include("playbooks.urls")),
    path("projects/", include("runs.urls")),
    path("projects/", include("hosts.urls")),
    path("projects/", include("workflows.urls")),
]

handler400 = "ui.errors.bad_request"
handler403 = "ui.errors.forbidden"
handler404 = "ui.errors.not_found"
handler500 = "ui.errors.server_error"
