import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserResponse(BaseModel):
    """Read-only profile. Deliberately has no `hashed_password` field."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID
    # Plain str, not EmailStr: demo addresses use the reserved `.local` domain,
    # which email validation rejects.
    email: str = Field(max_length=255)
    is_demo: bool
    created_at: datetime
    updated_at: datetime
