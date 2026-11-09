"""Red-phase stub (T030 replaces it)."""

import uuid
from typing import Any, Protocol, runtime_checkable

from fastapi import BackgroundTasks
from fastapi.security import HTTPAuthorizationCredentials
from google.oauth2 import id_token

from app.core.config import Settings

__all__ = ["id_token"]


@runtime_checkable
class TaskDispatcher(Protocol):
    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None: ...


class LocalTaskDispatcher:
    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        raise NotImplementedError


class CloudTasksDispatcher:
    def __init__(self, **kwargs: Any) -> None:
        raise NotImplementedError

    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        raise NotImplementedError


def get_task_dispatcher(settings: Settings) -> TaskDispatcher:
    raise NotImplementedError


async def verify_cloud_tasks_oidc_token(
    credentials: HTTPAuthorizationCredentials | None,
) -> dict[str, Any]:
    raise NotImplementedError
