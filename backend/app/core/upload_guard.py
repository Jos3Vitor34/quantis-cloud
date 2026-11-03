"""Refuse oversized upload bodies before FastAPI parses (and spools) the multipart form.

FastAPI reads the whole form before any dependency runs, so without this guard a client,
signed in or not, could stream an arbitrarily large body into a temporary file before
authentication, the rate limit or the per-tier size check ever ran. The guard caps every
`POST` to the upload path at the standard tier's limit plus multipart overhead, using the
declared `Content-Length` when present and counting streamed bytes otherwise. The exact
per-tier check (5 MB demo / 25 MB standard) still happens in `file_validator`.
"""

import contextlib

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import ErrorCode

# Room for the multipart boundaries, part headers and the `key_columns` field (<= 1000 chars).
MULTIPART_OVERHEAD_BYTES = 64 * 1024
_BYTES_PER_MB = 1024 * 1024


class _BodyTooLarge(Exception):
    pass


class UploadBodySizeGuard:
    def __init__(self, app: ASGIApp, *, path: str, max_file_bytes: int) -> None:
        self.app = app
        self.path = path
        self.max_file_bytes = max_file_bytes
        self.max_body_bytes = max_file_bytes + MULTIPART_OVERHEAD_BYTES

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != self.path:
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self.max_body_bytes:
            await self._reject(scope, receive, send)
            return

        received = 0
        exceeded = False

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            # Once the body was cut off, the app's own reply (FastAPI's generic 400 for an
            # unreadable body) is replaced by the 413 below.
            if not exceeded:
                await send(message)

        # FastAPI normally turns the interrupted read into a 400; if anything lets the
        # exception escape instead, it ends here.
        with contextlib.suppress(_BodyTooLarge):
            await self.app(scope, counting_receive, guarded_send)
        if exceeded:
            await self._reject(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            status_code=413,
            content={
                "detail": "The file exceeds the maximum upload size of "
                f"{self.max_file_bytes / _BYTES_PER_MB:g} MB.",
                "error_code": ErrorCode.AUDIT_FILE_TOO_LARGE.value,
            },
            # The rest of the body is never read, so the connection cannot be reused.
            headers={"Connection": "close"},
        )
        await response(scope, receive, send)
