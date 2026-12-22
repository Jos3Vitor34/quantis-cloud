"""Bound every request body before FastAPI reads and parses it.

FastAPI reads the whole body (and parses the JSON or spools the form) before any dependency runs,
so authentication, the rate limits and the schema limits all come too late to save memory. This
middleware uses the declared `Content-Length` when there is one and counts streamed bytes
otherwise:

- a body past its route's `max_bytes` is refused with that route's 413;
- on the routes that accept them, a *large* body is read only for a caller with a valid access
  token, up to a lower limit for a demo session, and only while one of a few slots is free.

The limits leave room for the multipart overhead; the exact per-tier upload check (5 MB demo /
25 MB standard) still happens in `file_validator`.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from fastapi.security.utils import get_authorization_scheme_param
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import AppError
from app.core.security import AccessTokenClaims, authenticate_access_token

Route = tuple[str, str]  # (method, path)


@dataclass(frozen=True, slots=True)
class SizeLimit:
    max_bytes: int
    too_large: AppError


@dataclass(frozen=True, slots=True)
class LargeBodies:
    """Bodies over `from_bytes`: signed-in callers only, at most `slots` at a time.

    `demo` is the lower limit of a demo session, which the access token tells apart.
    """

    from_bytes: int
    slots: int
    busy: AppError
    demo: SizeLimit | None = None


@dataclass(frozen=True, slots=True)
class BodyRule:
    max_bytes: int
    too_large: AppError
    large: LargeBodies | None = None


class _BodyRefused(Exception):
    """Interrupts the app's read of a body that was refused while it streamed in."""


class RequestBodyGuard:
    def __init__(self, app: ASGIApp, *, rules: Mapping[Route, BodyRule], default: BodyRule) -> None:
        self.app = app
        self.rules = rules
        self.default = default
        # Per instance and only touched from the event loop, so no lock is needed.
        self._large_in_flight: Counter[Route] = Counter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        route: Route = (scope["method"], scope["path"])
        rule = self.rules.get(route, self.default)
        headers = Headers(scope=scope)
        received = 0
        complete = False
        holds_slot = False
        answering = False
        caller: AccessTokenClaims | None = None
        refusal: AppError | None = None

        def refusal_for(size: int) -> AppError | None:
            """Why a body of `size` bytes may not be read; takes a slot for a large one.

            Returned, not raised: raising a rule's shared error would grow its traceback.
            """
            nonlocal caller, holds_slot
            if size > rule.max_bytes:
                return rule.too_large
            large = rule.large
            if large is None or size <= large.from_bytes:
                return None
            if caller is None:
                scheme, token = get_authorization_scheme_param(headers.get("authorization"))
                bearer = token if scheme.lower() == "bearer" else None
                try:
                    caller = authenticate_access_token(bearer)
                except AppError as error:
                    return error
            if caller.is_demo and large.demo is not None and size > large.demo.max_bytes:
                return large.demo.too_large
            if not holds_slot:
                if self._large_in_flight[route] >= large.slots:
                    return large.busy
                self._large_in_flight[route] += 1
                holds_slot = True
            return None

        async def guarded_receive() -> Message:
            nonlocal received, complete, refusal
            message = await receive()
            complete = not message.get("more_body", False)
            # Once the answer has started nothing parses the body any more.
            if message["type"] == "http.request" and not answering:
                received += len(message.get("body", b""))
                refusal = refusal_for(received)
                if refusal is not None:
                    raise _BodyRefused
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal answering
            # The app's own reply to the interrupted read (FastAPI's generic 400) is replaced
            # by the refusal below.
            if refusal is None:
                answering = True
                await send(message)

        declared = headers.get("content-length", "")
        if declared.isdecimal():
            refusal = refusal_for(int(declared))
        try:
            if refusal is None:
                await self.app(scope, guarded_receive, guarded_send)
        except _BodyRefused:
            pass  # An app that let the interrupted read escape; answered below all the same.
        finally:
            if holds_slot:
                self._large_in_flight[route] -= 1
        if refusal is not None:
            if refusal is not rule.too_large and not complete:
                await _drop(receive, rule.max_bytes - received)
            await _refuse(refusal, scope, receive, send)


async def _drop(receive: Receive, remaining: int) -> None:
    """Read and forget the rest of a refused body, up to the route's limit.

    A client that is still sending when the connection closes sees a network error instead of
    the answer, so it could neither renew its token after a 401 nor wait out a 429.
    """
    while remaining >= 0:
        message = await receive()
        remaining -= len(message.get("body", b""))
        if not message.get("more_body", False):  # the end of the body, or a disconnect
            return


async def _refuse(error: AppError, scope: Scope, receive: Receive, send: Send) -> None:
    response = JSONResponse(
        status_code=error.status_code,
        content={"detail": error.detail, "error_code": error.error_code.value},
        # The body may not have been read to its end, so the connection cannot be reused.
        headers={**(error.headers or {}), "Connection": "close"},
    )
    await response(scope, receive, send)
