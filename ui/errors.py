"""Error pages in the look of the app. They need neither database nor sign-in and also appear during outages"""

from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.utils.translation import gettext as _


def _page(request, status: int, title: str, text: str, retry: str = "") -> HttpResponse:
    if request.path.startswith("/api/"):
        return JsonResponse({"error": title}, status=status)
    theme = request.COOKIES.get("tachyon_theme")
    theme = theme if theme in ("dark", "light") else ""
    context = {"theme": theme, "title": title, "text": text, "code_number": status, "retry": retry}
    return HttpResponse(render_to_string("error.html", context), status=status)


def bad_request(request, exception=None):
    return _page(request, 400, _("Invalid request"), _("The browser sent something Tachyon does not understand"))


def forbidden(request, exception=None):
    return _page(
        request,
        403,
        _("No access"),
        _("Your account is not allowed to do this. Ask an administrator or the owner"),
    )


def not_found(request, exception=None):
    text = _("This page no longer exists, or you are not a member of the project")
    return _page(request, 404, _("Not found"), text)


def server_error(request):
    text = _("Tachyon ran into an error. Details are in the log of the server")
    return _page(request, 500, _("Something went wrong"), text, retry=request.path if request.method == "GET" else "")


def csrf_failure(request, reason=""):
    text = _("The form was open for too long, or you signed in again in another tab. Reload the page")
    return _page(request, 403, _("Page expired"), text, retry=request.path)
