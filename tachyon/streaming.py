"""Dateien und Exporte im asynchronen Server wirklich stückweise senden

Unter ASGI liest Django einen gewöhnlichen Iterator zuerst ganz in den Speicher und warnt davor («must consume
synchronous iterators»). Diese Middleware liest ihn in einem Thread, immer nur ein Stück voraus. Unter WSGI ändert sie
nichts
"""

from asgiref.sync import sync_to_async
from django.core.handlers.asgi import ASGIRequest

BATCH = 64 * 1024  # pro Gang in den Thread; Dateien kommen in Stücken von 4 KB


def _pieces(content):
    """Kleine Teile zusammenfassen, damit nicht jeder einzeln durch den Thread muss"""
    buffer, size = [], 0
    for part in content:
        buffer.append(part)
        size += len(part)
        if size >= BATCH:
            yield b"".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield b"".join(buffer)


async def _stream(content):
    pieces = _pieces(content)
    # thread_sensitive: derselbe Thread wie die View, also auch dieselbe Datenbankverbindung
    step = sync_to_async(lambda: next(pieces, None), thread_sensitive=True)
    try:
        while (part := await step()) is not None:
            yield part
    finally:
        await sync_to_async(pieces.close, thread_sensitive=True)()


class AsyncStreamingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.streaming and not response.is_async and isinstance(request, ASGIRequest):
            response.streaming_content = _stream(response.streaming_content)
        return response
