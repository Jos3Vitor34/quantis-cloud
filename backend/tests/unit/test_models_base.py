import uuid

from sqlalchemy import DateTime, Table
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampMixin, sql_in


class _ScratchBase(DeclarativeBase):
    """Throwaway registry so mixin tests never touch the real Base.metadata."""


class _CreatedOnly(CreatedAtMixin, _ScratchBase):
    __tablename__ = "created_only"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


class _Stamped(TimestampMixin, _ScratchBase):
    __tablename__ = "stamped"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


def _table(model: type[DeclarativeBase]) -> Table:
    table = model.__table__
    assert isinstance(table, Table)
    return table


def test_base_is_a_declarative_base() -> None:
    assert issubclass(Base, DeclarativeBase)


def test_base_metadata_has_deterministic_constraint_names() -> None:
    convention = Base.metadata.naming_convention

    assert convention["ix"] == "ix_%(column_0_label)s"
    assert {"uq", "ck", "fk", "pk"} <= convention.keys()


def test_created_at_is_non_null_timestamptz_with_defaults() -> None:
    column = _table(_CreatedOnly).c.created_at

    assert isinstance(column.type, DateTime)
    assert column.type.timezone is True
    assert column.nullable is False
    assert column.server_default is not None
    assert column.default is not None
    assert "updated_at" not in _table(_CreatedOnly).c


def test_timestamp_mixin_adds_auto_updating_updated_at() -> None:
    columns = _table(_Stamped).c

    assert "created_at" in columns
    updated_at = columns.updated_at
    assert isinstance(updated_at.type, DateTime)
    assert updated_at.type.timezone is True
    assert updated_at.nullable is False
    assert updated_at.server_default is not None
    assert updated_at.onupdate is not None


def test_sql_in_renders_a_check_body_with_sql_string_literals() -> None:
    assert sql_in("status", ("PENDING", "FAILED")) == "status IN ('PENDING', 'FAILED')"


def test_sql_in_escapes_single_quotes_the_sql_way() -> None:
    # Python's repr() would switch to double quotes, which PostgreSQL reads as an identifier.
    assert sql_in("label", ("it's",)) == "label IN ('it''s')"
