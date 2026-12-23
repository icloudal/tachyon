from django.http import RawPostDataException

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
