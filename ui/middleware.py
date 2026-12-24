from django.http import RawPostDataException
from django.shortcuts import redirect
from django.urls import reverse

from ui.errors import bad_request


class PermissionsPolicyMiddleware:
    """Switches off browser features that Tachyon never needs"""

    POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", self.POLICY)
        return response


class OldProjectNameMiddleware:
    """Page under a previous short name of a project: to the current address. Forms and the API work anyway
    (projects.permissions.find). Whoever may not see the project does not learn the new name"""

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
    """PostgreSQL cannot store or search NUL characters. In a form or an address they only come from broken or
    malicious requests: 400 instead of a server error"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        values = [v for _k, vs in request.GET.lists() for v in vs] + [request.path]
        # Webhooks, callback and API read the content themselves and are recognized by csrf_exempt
        form = request.content_type in FORMS and not getattr(view_func, "csrf_exempt", False)
        if request.method == "POST" and form:
            values += [v for _k, vs in request.POST.lists() for v in vs]
        if any("\x00" in v for v in values):
            return bad_request(request, None)
        return None

    def process_exception(self, request, exception):
        # Form sent to an address that expects JSON: the content was already read as a form above
        return bad_request(request, None) if isinstance(exception, RawPostDataException) else None


FORMS = ("application/x-www-form-urlencoded", "multipart/form-data")
