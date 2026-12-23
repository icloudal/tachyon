from django.http import RawPostDataException
from django.shortcuts import redirect
from django.urls import reverse

from ui.errors import bad_request


class PermissionsPolicyMiddleware:
    """Schaltet Browser-Funktionen ab, die Tachyon nie braucht"""

    POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", self.POLICY)
        return response


class OldProjectNameMiddleware:
    """Seite unter einem früheren Kurznamen eines Projekts: zur heutigen Adresse. Formulare und API gehen auch so
    (projects.permissions.find). Wer das Projekt nicht sehen darf, erfährt den neuen Namen nicht"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        slug, match = view_kwargs.get("slug"), request.resolver_match
        if not slug or request.method != "GET" or match.app_name == "api" or "HX-Request" in request.headers:
            return None
        from projects.models import ProjectAlias
        from projects.permissions import can

        alias = ProjectAlias.objects.filter(slug=slug).select_related("project").first()
        if alias is None or not can(request.user, alias.project, "view"):
            return None
        url = reverse(match.view_name, args=view_args, kwargs={**view_kwargs, "slug": alias.project.slug})
        query = request.META.get("QUERY_STRING", "")
        return redirect(f"{url}?{query}" if query else url)


class RejectNulMiddleware:
    """NUL-Zeichen kann PostgreSQL nicht speichern oder suchen. In einem Formular oder einer Adresse kommen sie nur von
    kaputten oder böswilligen Anfragen: 400 statt eines Serverfehlers"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        values = [v for _k, vs in request.GET.lists() for v in vs] + [request.path]
        # Webhooks, Callback und API lesen den Inhalt selbst und erkennt man an csrf_exempt
        form = request.content_type in FORMS and not getattr(view_func, "csrf_exempt", False)
        if request.method == "POST" and form:
            values += [v for _k, vs in request.POST.lists() for v in vs]
        if any("\x00" in v for v in values):
            return bad_request(request, None)
        return None

    def process_exception(self, request, exception):
        # Formular an eine Adresse, die JSON erwartet: der Inhalt ist oben schon als Formular gelesen
        return bad_request(request, None) if isinstance(exception, RawPostDataException) else None


FORMS = ("application/x-www-form-urlencoded", "multipart/form-data")
