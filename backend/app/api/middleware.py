from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import problem

TOO_LARGE = "The request body is larger than the allowed size."


class BodySizeLimitMiddleware:
    """Stop reading a request body as soon as it passes the limit.

    FastAPI stores the whole upload in a temporary file before our endpoint runs, so a check
    inside the endpoint would come after the disk is already full.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self._max_bytes:
            await problem(413, TOO_LARGE, code="file_too_large")(scope, receive, send)
            return

        received = 0

        # Content-Length can be absent (chunked requests), so the real bytes are counted too.
        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self._max_bytes:
                raise HTTPException(413, TOO_LARGE)
            return message

        await self._app(scope, limited_receive, send)
