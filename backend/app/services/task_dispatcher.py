"""How accepted work reaches its background worker (research.md section 4).

`ENV=local`, or a deployment without `CLOUD_TASKS_QUEUE_PATH`, runs `process_audit_job` as a
FastAPI background task in the same process. Staging/production enqueue a Google Cloud Tasks HTTP
task that POSTs to `/api/v1/internal/tasks/audit-jobs/{job_id}` with an OIDC token minted for
`CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL`; `verify_cloud_tasks_oidc_token` guards that endpoint.

Feature 004 dispatches transaction batch evaluations the same way: `process_batch_evaluation` as
a background task, or a task for `/api/v1/internal/tasks/batch-evaluations/{batch_id}`.
"""

import asyncio
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from functools import lru_cache
from http import HTTPStatus
from typing import Annotated, Any, Protocol, runtime_checkable

from fastapi import BackgroundTasks, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.api_core.exceptions import AlreadyExists
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import id_token

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.schemas.auth import ErrorCode
from app.services import audit_service, batch_anomaly_service

logger = logging.getLogger(__name__)

TASK_PATH_TEMPLATE = "/api/v1/internal/tasks/audit-jobs/{job_id}"
BATCH_TASK_PATH_TEMPLATE = "/api/v1/internal/tasks/batch-evaluations/{batch_id}"
# Feature 006: one task per job or batch. Cloud Tasks refuses a second task of the same name
# (ALREADY_EXISTS), which makes a repeated dispatch a no-op.
TASK_ID_TEMPLATE = "audit-job-{job_id}"
BATCH_TASK_ID_TEMPLATE = "batch-eval-{batch_id}"
DEFAULT_DISPATCH_DEADLINE_SECONDS = 600


@runtime_checkable
class TaskDispatcher(Protocol):
    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None: ...

    async def dispatch_batch_evaluation(
        self, batch_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None: ...


class LocalTaskDispatcher:
    """Runs the work after the 202 is sent, in this process (research.md section 1)."""

    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        background_tasks.add_task(audit_service.process_audit_job, job_id)

    async def dispatch_batch_evaluation(
        self, batch_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        background_tasks.add_task(batch_anomaly_service.process_batch_evaluation, batch_id)


class CloudTasksDispatcher:
    """Enqueues an OIDC-authenticated HTTP task for the internal worker endpoint.

    The request is built as plain dicts, which the GAPIC client accepts: this keeps the
    `google.cloud.tasks_v2` import (and its gRPC extension) out of everything but the real
    client, which is created on first use.

    Each task is named after its job or batch, and Cloud Tasks waits `dispatch_deadline_seconds`
    for the worker before it retries (Feature 006).
    """

    def __init__(
        self,
        *,
        queue_path: str,
        handler_url: str,
        service_account_email: str,
        audience: str,
        dispatch_deadline_seconds: int = DEFAULT_DISPATCH_DEADLINE_SECONDS,
        client: Any = None,
    ) -> None:
        required = {
            "CLOUD_TASKS_QUEUE_PATH": queue_path,
            "CLOUD_TASKS_HANDLER_URL": handler_url,
            "CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL": service_account_email,
            "CLOUD_TASKS_OIDC_AUDIENCE": audience,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"Cloud Tasks dispatch needs {', '.join(missing)}")
        self.queue_path = queue_path
        self.handler_url = handler_url.rstrip("/")
        self.service_account_email = service_account_email
        self.audience = audience
        self.dispatch_deadline_seconds = dispatch_deadline_seconds
        self._client = client

    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        await asyncio.to_thread(self._create_task, job_id)

    async def dispatch_batch_evaluation(
        self, batch_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        await asyncio.to_thread(self._create_batch_task, batch_id)

    def _create_task(self, job_id: uuid.UUID) -> None:
        self._enqueue(
            TASK_PATH_TEMPLATE.format(job_id=job_id),
            task_name=self._task_name(TASK_ID_TEMPLATE.format(job_id=job_id)),
        )
        logger.info("Audit job %s enqueued on Cloud Tasks", job_id)

    def _create_batch_task(self, batch_id: uuid.UUID) -> None:
        self._enqueue(
            BATCH_TASK_PATH_TEMPLATE.format(batch_id=batch_id),
            task_name=self._task_name(BATCH_TASK_ID_TEMPLATE.format(batch_id=batch_id)),
        )
        logger.info("Batch evaluation %s enqueued on Cloud Tasks", batch_id)

    def _task_name(self, task_id: str) -> str:
        return f"{self.queue_path}/tasks/{task_id}"

    def _enqueue(self, path: str, *, task_name: str) -> None:
        """Create one named, OIDC-authenticated HTTP POST task for a worker route of this API.

        A task of that name already there is success: the work is already queued (or done).
        """
        if self._client is None:
            from google.cloud import tasks_v2

            self._client = tasks_v2.CloudTasksClient()
        try:
            self._client.create_task(
                request={
                    "parent": self.queue_path,
                    "task": {
                        "name": task_name,
                        "dispatch_deadline": {"seconds": self.dispatch_deadline_seconds},
                        "http_request": {
                            "http_method": "POST",
                            "url": self.handler_url + path,
                            "oidc_token": {
                                "service_account_email": self.service_account_email,
                                "audience": self.audience,
                            },
                        },
                    },
                }
            )
        except AlreadyExists:
            logger.info("Cloud Tasks task %s already exists; treating as idempotent", task_name)


@lru_cache(maxsize=4)
def _cloud_tasks_dispatcher(
    queue_path: str,
    handler_url: str,
    service_account_email: str,
    audience: str,
    dispatch_deadline_seconds: int,
) -> CloudTasksDispatcher:
    """One dispatcher, and so one Cloud Tasks client, per configuration."""
    return CloudTasksDispatcher(
        queue_path=queue_path,
        handler_url=handler_url,
        service_account_email=service_account_email,
        audience=audience,
        dispatch_deadline_seconds=dispatch_deadline_seconds,
    )


_LOCAL_DISPATCHER = LocalTaskDispatcher()


def get_task_dispatcher(settings: Settings) -> TaskDispatcher:
    if settings.ENV == "local" or not settings.CLOUD_TASKS_QUEUE_PATH:
        return _LOCAL_DISPATCHER
    return _cloud_tasks_dispatcher(
        settings.CLOUD_TASKS_QUEUE_PATH,
        settings.CLOUD_TASKS_HANDLER_URL,
        settings.CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL,
        settings.CLOUD_TASKS_OIDC_AUDIENCE,
        settings.CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS,
    )


# --- The internal worker endpoint's guard -----------------------------------------------------

# The same scheme as the user-facing routes (openapi.yaml declares BearerAuth for both); here the
# bearer is a Google-signed OIDC ID token, not a Quantis access token.
oidc_bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT", scheme_name="BearerAuth")

_WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}

# Feature 006: Google's certificate responses are kept for their `Cache-Control: max-age`,
# clamped to [60, 3600] seconds (300 without one).
CERTS_CACHE_DEFAULT_TTL_SECONDS = 300.0
CERTS_CACHE_MIN_TTL_SECONDS = 60.0
CERTS_CACHE_MAX_TTL_SECONDS = 3600.0
# How often a refused token may force a fetch before the cached certificates expire (AC-3.2):
# anyone can post a forged token, and each would cost a blocking request to Google.
CERTS_REFETCH_COOLDOWN_SECONDS = 60.0
_MAX_AGE = re.compile(r"(?:^|,)\s*max-age\s*=\s*(\d+)\s*(?:,|$)", re.IGNORECASE)


def _cache_ttl(headers: Any) -> float:
    cache_control = next(
        (str(value) for name, value in dict(headers).items() if name.lower() == "cache-control"),
        "",
    )
    match = _MAX_AGE.search(cache_control)
    if match is None:
        return CERTS_CACHE_DEFAULT_TTL_SECONDS
    return min(max(float(match.group(1)), CERTS_CACHE_MIN_TTL_SECONDS), CERTS_CACHE_MAX_TTL_SECONDS)


class _CachedCertsRequest:
    """A `google.auth` transport that keeps successful GET responses (Google's certificates) in
    memory until they expire, so most verifications make no network call.

    Thread-safe: verifications run in worker threads. Whether the last call on this thread was
    answered from the cache is kept per thread, for `_verify`'s retry.
    """

    def __init__(
        self,
        request: Callable[..., Any] | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._request: Callable[..., Any] = request if request is not None else Request()
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, Any]] = {}
        self._invalidated_at: float | None = None
        self._local = threading.local()

    def __call__(self, url: str, method: str = "GET", **kwargs: Any) -> Any:
        self._local.hit = False
        if method.upper() != "GET":
            return self._request(url, method=method, **kwargs)
        with self._lock:
            entry = self._entries.get(url)
        if entry is not None and self._clock() < entry[0]:
            self._local.hit = True
            return entry[1]
        response = self._request(url, method=method, **kwargs)
        if response.status == HTTPStatus.OK:
            expires_at = self._clock() + _cache_ttl(response.headers)
            with self._lock:
                self._entries[url] = (expires_at, response)
        return response

    def invalidate(self) -> bool:
        """Forget the certificates, unless that already happened within the cooldown."""
        with self._lock:
            now = self._clock()
            if (
                self._invalidated_at is not None
                and now - self._invalidated_at < CERTS_REFETCH_COOLDOWN_SECONDS
            ):
                return False
            self._invalidated_at = now
            self._entries.clear()
            return True

    def reset_hit(self) -> None:
        self._local.hit = False

    @property
    def last_call_was_a_hit(self) -> bool:
        return bool(getattr(self._local, "hit", False))


# One cache, over one HTTP transport that reuses its connections.
_CERTS_REQUEST = _CachedCertsRequest()


def _rejected(detail: str) -> AppError:
    return AppError(ErrorCode.AUTH_TOKEN_INVALID, detail, headers=_WWW_AUTHENTICATE)


def _verify(token: str, audience: str) -> dict[str, Any]:
    """Check the token against Google's public certificates (blocking network I/O on a miss).

    A token refused on cached certificates is checked once more on a fresh fetch, at most once
    per cooldown: Google may have rotated its keys since the certificates were cached.
    """
    _CERTS_REQUEST.reset_hit()
    try:
        claims: dict[str, Any] = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
            token, _CERTS_REQUEST, audience=audience
        )
    except ValueError:
        if not _CERTS_REQUEST.last_call_was_a_hit or not _CERTS_REQUEST.invalidate():
            raise
        claims = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
            token, _CERTS_REQUEST, audience=audience
        )
    return claims


async def verify_cloud_tasks_oidc_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(oidc_bearer_scheme)],
) -> dict[str, Any]:
    """The verified claims of the Cloud Tasks OIDC token, else `401 AUTH_TOKEN_INVALID`.

    Google must have signed the token for `CLOUD_TASKS_OIDC_AUDIENCE` (issuer and expiry are
    checked by `verify_oauth2_token`), and it must name `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL` with a
    verified email. With either setting blank every token is refused.
    """
    if credentials is None:
        raise _rejected("Missing or malformed bearer token.")
    settings = get_settings()
    audience = settings.CLOUD_TASKS_OIDC_AUDIENCE
    expected_email = settings.CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL
    if not audience or not expected_email:
        logger.warning("Cloud Tasks OIDC verification is not configured; task refused")
        raise _rejected("Invalid Cloud Tasks token.")
    try:
        claims = await asyncio.to_thread(_verify, credentials.credentials, audience)
    except (ValueError, GoogleAuthError) as exc:
        logger.info("Cloud Tasks token refused: %s", exc)
        raise _rejected("Invalid Cloud Tasks token.") from exc
    if claims.get("email") != expected_email or claims.get("email_verified") is not True:
        logger.warning("Cloud Tasks token for an unexpected identity refused")
        raise _rejected("Invalid Cloud Tasks token.")
    return claims
