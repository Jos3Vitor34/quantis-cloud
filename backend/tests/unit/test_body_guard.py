"""`RequestBodyGuard`: request bodies are bounded before anything parses them."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.body_guard import BodyRule, LargeBodies, RequestBodyGuard, SizeLimit
from app.core.exceptions import AppError, ErrorCode
from app.core.security import create_access_token

DEFAULT_LIMIT = 100
UPLOAD_LIMIT = 1_000
DEMO_LIMIT = 700
LARGE_FROM = 400
UPLOADS = "/uploads"


def too_large(detail: str) -> AppError:
    return AppError(ErrorCode.VALIDATION_ERROR, detail, status_code=413)


def guarded(app: ASGIApp, *, slots: int = 1) -> RequestBodyGuard:
    return RequestBodyGuard(
        app,
        rules={
            ("POST", UPLOADS): BodyRule(
                max_bytes=UPLOAD_LIMIT,
                too_large=too_large("Upload too large."),
                large=LargeBodies(
                    from_bytes=LARGE_FROM,
                    slots=slots,
                    busy=AppError(
                        ErrorCode.AUDIT_RATE_LIMITED,
                        "Busy.",
                        status_code=429,
                        headers={"Retry-After": "5"},
                    ),
                    demo=SizeLimit(DEMO_LIMIT, too_large("Too large for a demo.")),
                ),
            )
        },
        default=BodyRule(max_bytes=DEFAULT_LIMIT, too_large=too_large("Body too large.")),
    )


class Reader:
    """An app that reads the whole body, then waits for `release` before it answers."""

    def __init__(self) -> None:
        self.bodies: list[int] = []
        self.reading = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.error: Exception | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        size = 0
        while True:
            message = await receive()
            size += len(message.get("body", b""))
            if not message.get("more_body", False):
                break
        self.bodies.append(size)
        self.reading.set()
        await self.release.wait()
        if self.error is not None:
            raise self.error
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def client_for(app: ASGIApp) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def token(*, age: timedelta = timedelta(0), is_demo: bool = False) -> str:
    return create_access_token(
        user_id=uuid.uuid4(), email="a@quantis.io", is_demo=is_demo, now=datetime.now(UTC) - age
    )


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


async def streamed(size: int, piece: int = 50) -> AsyncIterator[bytes]:
    """A body sent without `Content-Length`."""
    while size > 0:
        yield b"a" * min(piece, size)
        size -= piece


# --- Size ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True], ids=["declared", "streamed"])
async def test_a_body_of_exactly_the_limit_reaches_the_app(stream: bool) -> None:
    reader = Reader()
    async with client_for(guarded(reader)) as client:
        response = await client.post(
            "/login", content=streamed(DEFAULT_LIMIT) if stream else b"a" * DEFAULT_LIMIT
        )

    assert response.status_code == 200
    assert reader.bodies == [DEFAULT_LIMIT]


@pytest.mark.parametrize("stream", [False, True], ids=["declared", "streamed"])
async def test_a_body_past_the_limit_is_a_413_and_the_app_never_gets_it(stream: bool) -> None:
    reader = Reader()
    size = DEFAULT_LIMIT + 1
    async with client_for(guarded(reader)) as client:
        response = await client.post("/login", content=streamed(size) if stream else b"a" * size)

    assert ("content-length" in response.request.headers) is not stream
    assert response.status_code == 413
    assert response.json() == {"detail": "Body too large.", "error_code": "VALIDATION_ERROR"}
    assert response.headers["connection"] == "close"
    assert reader.bodies == []


@pytest.mark.parametrize("method", ["GET", "PUT", "PATCH", "DELETE"])
async def test_the_default_limit_covers_every_other_method_of_a_listed_path(method: str) -> None:
    async with client_for(guarded(Reader())) as client:
        response = await client.request(method, UPLOADS, content=b"a" * (DEFAULT_LIMIT + 1))

    assert response.status_code == 413
    assert response.json()["detail"] == "Body too large."


async def test_a_listed_route_uses_its_own_limit_and_error() -> None:
    reader = Reader()
    async with client_for(guarded(reader)) as client:
        at_limit = await client.post(UPLOADS, content=b"a" * UPLOAD_LIMIT, headers=bearer(token()))
        past_limit = await client.post(
            UPLOADS, content=b"a" * (UPLOAD_LIMIT + 1), headers=bearer(token())
        )

    assert at_limit.status_code == 200
    assert past_limit.status_code == 413
    assert past_limit.json()["detail"] == "Upload too large."
    assert reader.bodies == [UPLOAD_LIMIT]


async def test_the_413_replaces_the_frameworks_own_answer_to_an_interrupted_body() -> None:
    app = FastAPI()

    @app.post("/login")
    async def login(payload: dict[str, str]) -> dict[str, str]:
        return payload

    async with client_for(guarded(app)) as client:
        response = await client.post("/login", content=streamed(DEFAULT_LIMIT + 1))

    assert response.status_code == 413
    assert response.json()["detail"] == "Body too large."


async def test_body_bytes_that_arrive_after_the_answer_started_do_not_start_a_second_one() -> None:
    async def answers_first(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        while (await receive()).get("more_body", False):
            pass
        await send({"type": "http.response.body", "body": b"ok"})

    async with client_for(guarded(answers_first)) as client:
        response = await client.post("/login", content=streamed(DEFAULT_LIMIT * 2))

    assert response.status_code == 200
    assert response.text == "ok"


async def test_other_connection_types_pass_through() -> None:
    seen: list[str] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(scope["type"])

    async def receive() -> Message:
        return {"type": "lifespan.startup"}

    async def send(_: Message) -> None:
        return None

    await guarded(app)({"type": "lifespan"}, receive, send)

    assert seen == ["lifespan"]


# --- Large bodies: signed-in callers only, a few at a time --------------------------------------


@pytest.mark.parametrize("stream", [False, True], ids=["declared", "streamed"])
@pytest.mark.parametrize(
    ("authorization", "code", "detail"),
    [
        (None, "AUTH_TOKEN_INVALID", "Missing or malformed bearer token."),
        ("Basic abc", "AUTH_TOKEN_INVALID", "Missing or malformed bearer token."),
        ("Bearer", "AUTH_TOKEN_INVALID", "Missing or malformed bearer token."),
        ("Bearer nope", "AUTH_TOKEN_INVALID", "Invalid access token."),
        ("expired", "AUTH_TOKEN_EXPIRED", "Access token has expired."),
    ],
)
async def test_a_large_body_needs_a_valid_access_token(
    stream: bool, authorization: str | None, code: str, detail: str
) -> None:
    if authorization == "expired":
        authorization = f"Bearer {token(age=timedelta(hours=1))}"
    reader = Reader()
    size = LARGE_FROM + 1
    async with client_for(guarded(reader)) as client:
        response = await client.post(
            UPLOADS,
            content=streamed(size) if stream else b"a" * size,
            headers={} if authorization is None else {"Authorization": authorization},
        )

    assert response.status_code == 401
    assert response.json() == {"detail": detail, "error_code": code}
    assert response.headers["www-authenticate"] == "Bearer"
    assert reader.bodies == []


async def refused_upload(
    size: int, *, declared: bool, signed_in: bool = True, is_demo: bool = False
) -> tuple[httpx.Response, int]:
    """Send `size` bytes while no slot is free: the answer, and how many bytes were read."""
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        async for piece in streamed(size):
            sent += len(piece)
            yield piece

    headers = bearer(token(is_demo=is_demo)) if signed_in else {}
    if declared:
        headers["Content-Length"] = str(size)
    async with client_for(guarded(Reader(), slots=0)) as client:
        response = await client.post(UPLOADS, content=body(), headers=headers)
    return response, sent


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "streamed"])
@pytest.mark.parametrize(("signed_in", "status"), [(False, 401), (True, 429)])
async def test_a_refused_body_within_the_limit_is_read_to_its_end_and_dropped(
    declared: bool, signed_in: bool, status: int
) -> None:
    # A browser still sending when the connection closes reports a network error: the SPA would
    # neither renew an expired token (401) nor say when to retry (429).
    response, read = await refused_upload(UPLOAD_LIMIT, declared=declared, signed_in=signed_in)

    assert response.status_code == status
    assert read == UPLOAD_LIMIT


@pytest.mark.parametrize("stream", [False, True], ids=["declared", "streamed"])
async def test_a_demo_session_has_its_own_limit(stream: bool) -> None:
    reader = Reader()

    async def upload(size: int, *, is_demo: bool) -> httpx.Response:
        content = streamed(size) if stream else b"a" * size
        return await client.post(UPLOADS, content=content, headers=bearer(token(is_demo=is_demo)))

    async with client_for(guarded(reader)) as client:
        demo_at_limit = await upload(DEMO_LIMIT, is_demo=True)
        demo_past_limit = await upload(DEMO_LIMIT + 1, is_demo=True)
        standard = await upload(DEMO_LIMIT + 1, is_demo=False)

    assert demo_at_limit.status_code == standard.status_code == 200
    assert demo_past_limit.status_code == 413
    assert demo_past_limit.json() == {
        "detail": "Too large for a demo.",
        "error_code": "VALIDATION_ERROR",
    }
    assert reader.bodies == [DEMO_LIMIT, DEMO_LIMIT + 1]


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "streamed"])
async def test_a_body_too_large_for_a_demo_is_dropped_without_waiting_for_a_slot(
    declared: bool,
) -> None:
    # Read to its end like any other refusal within the route's limit, so the browser shows the
    # answer. No slot is free here: a streamed body meets that first, a declared one does not.
    response, read = await refused_upload(UPLOAD_LIMIT, declared=declared, is_demo=True)

    assert response.status_code == (413 if declared else 429)
    assert read == UPLOAD_LIMIT


async def test_a_body_declared_past_the_limit_is_not_read_at_all() -> None:
    response, read = await refused_upload(UPLOAD_LIMIT + 1, declared=True)

    assert response.status_code == 413
    assert read == 0


async def test_a_refused_body_that_goes_past_the_limit_is_not_read_further() -> None:
    sent = 0

    async def endless() -> AsyncIterator[bytes]:
        nonlocal sent
        while True:
            sent += 50
            yield b"a" * 50

    async with client_for(guarded(Reader())) as client:
        response = await client.post(UPLOADS, content=endless())

    assert response.status_code == 401
    assert sent <= UPLOAD_LIMIT + 50


async def test_a_client_that_leaves_while_its_refused_body_is_dropped_ends_the_request() -> None:
    messages: list[Message] = [
        {"type": "http.request", "body": b"a" * (LARGE_FROM + 1), "more_body": True},
        {"type": "http.disconnect"},
    ]
    statuses: list[int] = []

    async def receive() -> Message:
        return messages.pop(0)

    async def send(message: Message) -> None:
        statuses.append(message.get("status", 0))

    scope = {"type": "http", "method": "POST", "path": UPLOADS, "headers": []}
    await guarded(Reader())(scope, receive, send)

    assert messages == []
    assert statuses[:1] == [401]


async def test_a_body_that_is_not_large_is_left_to_the_routes_own_checks() -> None:
    reader = Reader()
    async with client_for(guarded(reader)) as client:
        response = await client.post(UPLOADS, content=b"a" * LARGE_FROM)

    assert response.status_code == 200
    assert reader.bodies == [LARGE_FROM]


@pytest.mark.parametrize("stream", [False, True], ids=["declared", "streamed"])
async def test_a_large_body_is_refused_while_every_slot_is_taken(stream: bool) -> None:
    reader = Reader()
    reader.release.clear()
    size = LARGE_FROM + 1
    async with client_for(guarded(reader, slots=1)) as client:
        first = asyncio.create_task(
            client.post(UPLOADS, content=b"a" * size, headers=bearer(token()))
        )
        await reader.reading.wait()

        second = await client.post(
            UPLOADS, content=streamed(size) if stream else b"a" * size, headers=bearer(token())
        )
        reader.release.set()

        assert (await first).status_code == 200
        third = await client.post(UPLOADS, content=b"a" * size, headers=bearer(token()))

    assert second.status_code == 429
    assert second.json() == {"detail": "Busy.", "error_code": "AUDIT_RATE_LIMITED"}
    assert second.headers["retry-after"] == "5"
    assert third.status_code == 200


async def test_small_bodies_are_served_while_every_slot_is_taken() -> None:
    reader = Reader()
    reader.release.clear()
    async with client_for(guarded(reader, slots=1)) as client:
        large = asyncio.create_task(
            client.post(UPLOADS, content=b"a" * (LARGE_FROM + 1), headers=bearer(token()))
        )
        await reader.reading.wait()
        reader.reading.clear()
        small = asyncio.create_task(client.post(UPLOADS, content=b"a" * LARGE_FROM))
        await reader.reading.wait()
        reader.release.set()

        assert (await small).status_code == 200
        assert (await large).status_code == 200


async def test_a_slot_is_given_back_when_the_app_fails() -> None:
    reader = Reader()
    reader.error = RuntimeError("boom")
    body = b"a" * (LARGE_FROM + 1)
    async with client_for(guarded(reader, slots=1)) as client:
        with pytest.raises(RuntimeError, match="boom"):
            await client.post(UPLOADS, content=body, headers=bearer(token()))
        reader.error = None

        response = await client.post(UPLOADS, content=body, headers=bearer(token()))

    assert response.status_code == 200


async def test_a_slot_is_given_back_when_a_large_body_grows_past_the_limit() -> None:
    reader = Reader()
    async with client_for(guarded(reader, slots=1)) as client:
        refused = await client.post(
            UPLOADS, content=streamed(UPLOAD_LIMIT + 1), headers=bearer(token())
        )
        accepted = await client.post(
            UPLOADS, content=streamed(UPLOAD_LIMIT), headers=bearer(token())
        )

    assert refused.status_code == 413
    assert accepted.status_code == 200


async def test_refusals_do_not_pile_up_state_on_the_configured_errors() -> None:
    # Raising one shared exception again and again grows its traceback, frames included.
    reader = Reader()
    guard = guarded(reader, slots=0)
    async with client_for(guard) as client:
        for content in (b"a" * (UPLOAD_LIMIT + 1), b"a" * UPLOAD_LIMIT, streamed(UPLOAD_LIMIT)):
            response = await client.post(UPLOADS, content=content, headers=bearer(token()))
            assert response.status_code in {413, 429}

    rule = guard.rules["POST", UPLOADS]
    assert rule.large is not None
    assert rule.large.demo is not None
    for error in (rule.too_large, rule.large.busy, rule.large.demo.too_large):
        assert error.__traceback__ is None
        assert error.__context__ is None


# --- The limits the API runs with ---------------------------------------------------------------

LOGIN_PATH = "/api/v1/auth/login"
AUDITS_PATH = "/api/v1/audits"
BATCHES_PATH = "/api/v1/batches"
KIB = 1024
MIB = 1024 * 1024


@pytest.fixture
async def api() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    async with client_for(create_app()) as client:
        yield client


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/register",
        LOGIN_PATH,
        "/api/v1/auth/demo",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/internal/maintenance/sweep",
        f"/api/v1/internal/tasks/audit-jobs/{uuid.UUID(int=1)}",
        "/api/v1/unknown",
    ],
)
async def test_the_api_caps_every_other_route_at_16_kib(api: httpx.AsyncClient, path: str) -> None:
    response = await api.post(path, content=b"[" + b"0," * 8 * KIB)

    assert response.status_code == 413
    assert response.json() == {
        "detail": "The request body exceeds the maximum size of 16 KB.",
        "error_code": "VALIDATION_ERROR",
    }


async def test_the_api_caps_a_transaction_batch_at_5_mib(api: httpx.AsyncClient) -> None:
    response = await api.post(BATCHES_PATH, content=b" " * (5 * MIB + 1), headers=bearer(token()))

    assert response.status_code == 413
    assert response.json() == {
        "detail": "The transaction batch exceeds the maximum size of 5 MB.",
        "error_code": "VALIDATION_ERROR",
    }


async def test_the_api_caps_a_demo_upload_before_it_is_spooled(api: httpx.AsyncClient) -> None:
    # Cloud Run's /tmp is memory, and anyone can open a demo session.
    limit = 5 * MIB + 64 * KIB

    response = await api.post(
        AUDITS_PATH, content=b" " * (limit + 1), headers=bearer(token(is_demo=True))
    )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "The file exceeds the maximum upload size of 5 MB.",
        "error_code": "AUDIT_FILE_TOO_LARGE",
    }


@pytest.mark.parametrize(
    ("path", "large_from"), [(BATCHES_PATH, 256 * KIB), (AUDITS_PATH, 1 * MIB)]
)
async def test_the_api_reads_a_large_body_only_for_a_signed_in_caller(
    api: httpx.AsyncClient, path: str, large_from: int
) -> None:
    response = await api.post(path, content=b" " * (large_from + 1))

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


@pytest.mark.parametrize(
    ("path", "slots", "code"),
    [(BATCHES_PATH, 1, "BATCH_EVALUATION_RATE_LIMITED"), (AUDITS_PATH, 3, "AUDIT_RATE_LIMITED")],
)
async def test_the_api_reads_only_a_few_large_bodies_at_once(
    api: httpx.AsyncClient, path: str, slots: int, code: str
) -> None:
    # One dense audit at the row and column caps peaks at about 770 MiB of the instance's 1 GiB.
    unfinished = asyncio.Event()

    async def held_open() -> AsyncIterator[bytes]:
        # The start of a file part, so the multipart parser keeps reading (JSON is read whole).
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        yield b"a" * (MIB + 1)
        await unfinished.wait()

    headers = {"Content-Type": "multipart/form-data; boundary=x"}
    pending = [
        asyncio.create_task(api.post(path, content=held_open(), headers=headers | bearer(token())))
        for _ in range(slots)
    ]
    await asyncio.sleep(0.1)

    refused = await api.post(path, content=b" " * (MIB + 1), headers=bearer(token()))

    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    assert refused.status_code == 429
    assert refused.json()["error_code"] == code
    assert refused.headers["retry-after"] == "5"
