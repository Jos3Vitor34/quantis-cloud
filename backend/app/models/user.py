import uuid

from sqlalchemy import Boolean, CheckConstraint, Integer, String, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("token_version >= 0", name="token_version_non_negative"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), index=True
    )
    # Access tokens carry this number: raising it ends all of them at once (domain.md 2.1).
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
