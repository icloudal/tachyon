"""Streaming under ASGI: without a warning and without reading everything into memory first"""

import warnings

import pytest
from asgiref.sync import async_to_sync
from django.http import HttpResponse, StreamingHttpResponse
from django.test import AsyncClient, AsyncRequestFactory, RequestFactory
from django.urls import reverse

from tachyon.streaming import BATCH, AsyncStreamingMiddleware
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401


def test_reads_only_as_far_as_needed():
    seen = []

    def parts():
        for i in range(10):
            seen.append(i)
            yield b"x" * BATCH

    async def first():
        response = AsyncStreamingMiddleware(lambda r: StreamingHttpResponse(parts()))(AsyncRequestFactory().get("/"))
        assert response.is_async
        it = aiter(response)
        chunk = await anext(it)
        await it.aclose()
        return chunk

    assert async_to_sync(first)() == b"x" * BATCH and seen == [0]


def test_other_responses_stay_as_they_are():
    plain = AsyncStreamingMiddleware(lambda r: HttpResponse("ok"))(AsyncRequestFactory().get("/"))
    wsgi = AsyncStreamingMiddleware(lambda r: StreamingHttpResponse([b"a", b"b"]))(RequestFactory().get("/"))
    assert plain.content == b"ok" and not wsgi.is_async and b"".join(wsgi.streaming_content) == b"ab"


@pytest.mark.django_db(transaction=True)
def test_csv_export_without_warning(tpl):  # noqa: F811
    async def get():
        client = AsyncClient()
        await client.alogin(username="owner", password=PW)
        response = await client.get(reverse("dashboards:jobs") + "?format=csv")
        return b"".join([part async for part in response])

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert async_to_sync(get)().startswith(b"\xef\xbb\xbfJob,")
