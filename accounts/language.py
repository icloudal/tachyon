"""Language of the interface: saved choice of the user, else cookie, else browser, else English"""

from django.conf import settings
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils import translation
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import get_supported_language_variant
from django.utils.translation.trans_real import parse_accept_lang_header
from django.views.decorators.http import require_POST

LANGUAGE_CODES = {code for code, _name in settings.LANGUAGES}


def requested_language(request) -> str:
    """Language from cookie or browser, empty if Tachyon knows none of them"""
    cookie = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
    if cookie in LANGUAGE_CODES:
        return cookie
    for code, _weight in parse_accept_lang_header(request.headers.get("accept-language", "")):
        if code == "*":
            break
        try:
            return get_supported_language_variant(code)
        except LookupError:
            continue
    return ""


class UserLanguageMiddleware:
    """After signing in, the language saved in the profile applies, on every device. If none is saved yet, the language
    of the browser is taken over, so that messages in jobs and emails use it too"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        lang = getattr(user, "language", "") if user is not None and user.is_authenticated else ""
        if lang not in LANGUAGE_CODES:
            lang = requested_language(request)
            if lang and user is not None and user.is_authenticated:
                user.language = lang
                user.save(update_fields=["language"])
        lang = lang or settings.FALLBACK_LANGUAGE
        translation.activate(lang)
        request.LANGUAGE_CODE = lang
        return self.get_response(request)


@require_POST
def set_language(request):
    """Choose a language: as a cookie for everyone, for signed-in users also in the profile"""
    lang = request.POST.get("language", "")
    target = request.POST.get("next") or request.headers.get("referer") or ""
    if not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = reverse("home")
    response = HttpResponseRedirect(target)
    if lang not in LANGUAGE_CODES:
        return response
    user = request.user
    if user.is_authenticated and user.language != lang:
        user.language = lang
        user.save(update_fields=["language"])
    translation.activate(lang)
    response.set_cookie(
        settings.LANGUAGE_COOKIE_NAME,
        lang,
        max_age=settings.LANGUAGE_COOKIE_AGE,
        secure=settings.LANGUAGE_COOKIE_SECURE,
        httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
        samesite=settings.LANGUAGE_COOKIE_SAMESITE,
    )
    return response
