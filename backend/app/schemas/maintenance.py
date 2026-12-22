"""Maintenance sweep schema; mirrors `MaintenanceSweepResponse` in `specs/openapi.yaml`."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Count = Annotated[int, Field(ge=0)]


class MaintenanceSweepResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovered_audit_jobs: Count
    recovered_batch_evaluations: Count
    deleted_demo_users: Count
    deleted_audit_jobs: Count
    deleted_batch_evaluations: Count
    deleted_refresh_tokens: Count
    deleted_local_files: Count
    executed_at: datetime
