from datetime import date

from sqlalchemy import CheckConstraint, Date, Integer, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class VertexDailyUsage(TimestampMixin, Base):
    """Vertex AI attempts of the whole project on one UTC day (specs/domain.md section 2.10)."""

    __tablename__ = "vertex_daily_usage"
    __table_args__ = (CheckConstraint("attempts >= 0", name="attempts_non_negative"),)

    usage_date: Mapped[date] = mapped_column(Date, primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
