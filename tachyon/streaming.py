"""Really send files and exports in pieces with the asynchronous server

Under ASGI, Django first reads an ordinary iterator completely into memory and warns about it ("must consume
synchronous iterators"). This middleware reads it in a thread, always only one piece ahead. Under WSGI it changes
nothing"""

from asgiref.sync import sync_to_async
from django.core.handlers.asgi import ASGIRequest

BATCH = 64 * 1024  # per trip into the thread; files come in pieces of 4 KB


def _pieces(content):
    """Combine small parts, so that not every single one has to go through the thread"""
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
    # thread_sensitive: the same thread as the view, so also the same database connection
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
