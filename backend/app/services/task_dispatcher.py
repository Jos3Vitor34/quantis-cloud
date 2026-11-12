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
import uuid
from functools import lru_cache
from typing import Annotated, Any, Protocol, runtime_checkable

from fastapi import BackgroundTasks, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import id_token

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthError
from app.schemas.auth import ErrorCode
from app.services import audit_service, batch_anomaly_service

logger = logging.getLogger(__name__)

TASK_PATH_TEMPLATE = "/api/v1/internal/tasks/audit-jobs/{job_id}"
BATCH_TASK_PATH_TEMPLATE = "/api/v1/internal/tasks/batch-evaluations/{batch_id}"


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
    """

    def __init__(
        self,
        *,
        queue_path: str,
        handler_url: str,
        service_account_email: str,
        audience: str,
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
        self._enqueue(TASK_PATH_TEMPLATE.format(job_id=job_id))
        logger.info("Audit job %s enqueued on Cloud Tasks", job_id)

    def _create_batch_task(self, batch_id: uuid.UUID) -> None:
        self._enqueue(BATCH_TASK_PATH_TEMPLATE.format(batch_id=batch_id))
        logger.info("Batch evaluation %s enqueued on Cloud Tasks", batch_id)

    def _enqueue(self, path: str) -> None:
        """Create one OIDC-authenticated HTTP POST task for a worker route of this API."""
        if self._client is None:
            from google.cloud import tasks_v2

            self._client = tasks_v2.CloudTasksClient()
        self._client.create_task(
            request={
                "parent": self.queue_path,
                "task": {
                    "http_request": {
                        "http_method": "POST",
                        "url": self.handler_url + path,
                        "oidc_token": {
                            "service_account_email": self.service_account_email,
                            "audience": self.audience,
                        },
                    }
                },
            }
        )


@lru_cache(maxsize=4)
def _cloud_tasks_dispatcher(
    queue_path: str, handler_url: str, service_account_email: str, audience: str
) -> CloudTasksDispatcher:
    """One dispatcher, and so one Cloud Tasks client, per configuration."""
    return CloudTasksDispatcher(
        queue_path=queue_path,
        handler_url=handler_url,
        service_account_email=service_account_email,
        audience=audience,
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
    )


# --- The internal worker endpoint's guard -----------------------------------------------------

# The same scheme as the user-facing routes (openapi.yaml declares BearerAuth for both); here the
# bearer is a Google-signed OIDC ID token, not a Quantis access token.
oidc_bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT", scheme_name="BearerAuth")

_WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}
# One HTTP transport for Google's certificate fetches, reusing its connections.
_CERTS_REQUEST = Request()


def _rejected(detail: str) -> AuthError:
    return AuthError(ErrorCode.AUTH_TOKEN_INVALID, detail, headers=_WWW_AUTHENTICATE)


def _verify(token: str, audience: str) -> dict[str, Any]:
    # Fetches (and checks against) Google's public certificates: blocking network I/O.
    claims: dict[str, Any] = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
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
