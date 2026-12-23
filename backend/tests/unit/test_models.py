from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Table,
    Uuid,
)

from app.models import Base, RefreshToken, User


def _table(name: str) -> Table:
    return Base.metadata.tables[name]


def _is_timestamptz(column: Column[object]) -> bool:
    return isinstance(column.type, DateTime) and column.type.timezone


def _index_names(table: Table) -> dict[str, bool]:
    return {str(index.name): index.unique for index in table.indexes}


def test_user_table_columns_match_data_model() -> None:
    columns = _table("users").c

    assert isinstance(columns.id.type, Uuid)
    assert columns.id.primary_key is True
    assert isinstance(columns.email.type, String)
    assert columns.email.type.length == 255
    assert columns.email.nullable is False
    assert isinstance(columns.hashed_password.type, String)
    assert columns.hashed_password.type.length == 255
    assert columns.hashed_password.nullable is False
    assert isinstance(columns.is_demo.type, Boolean)
    assert columns.is_demo.nullable is False
    assert columns.is_demo.server_default is not None
    for name in ("created_at", "updated_at"):
        assert _is_timestamptz(columns[name])
        assert columns[name].nullable is False


def test_user_email_is_unique_and_indexed() -> None:
    table = _table("users")

    assert _index_names(table)["ix_users_email"] is True
    assert "ix_users_is_demo" in _index_names(table)


def test_the_token_version_of_a_user_starts_at_zero_and_is_never_negative() -> None:
    table = _table("users")
    column = table.c.token_version

    assert isinstance(column.type, Integer)
    assert column.nullable is False
    assert column.default is not None
    # The revision that is live during the migration inserts users without this column.
    assert column.server_default is not None
    assert "ck_users_token_version_non_negative" in {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }


def test_user_defaults_are_applied_python_side() -> None:
    user = User(email="a@b.co", hashed_password="$argon2id$x")

    assert _table("users").c.id.default is not None
    assert _table("users").c.is_demo.default is not None
    assert user.email == "a@b.co"


def test_refresh_token_table_columns_match_data_model() -> None:
    columns = _table("refresh_tokens").c

    assert isinstance(columns.id.type, Uuid)
    assert columns.id.primary_key is True
    assert isinstance(columns.token_hash.type, String)
    assert columns.token_hash.type.length == 64
    assert columns.token_hash.nullable is False
    assert columns.expires_at.nullable is False
    assert _is_timestamptz(columns.expires_at)
    assert columns.revoked_at.nullable is True
    assert _is_timestamptz(columns.revoked_at)
    assert columns.created_at.nullable is False
    assert "updated_at" not in columns


def test_a_refresh_token_knows_its_family_and_the_end_of_its_session() -> None:
    table = _table("refresh_tokens")
    columns = table.c

    assert isinstance(columns.family_id.type, Uuid)
    assert _is_timestamptz(columns.session_expires_at)
    # Rows from before the migration, and from the revision that is live during it, have neither.
    assert columns.family_id.nullable is True
    assert columns.session_expires_at.nullable is True
    assert _index_names(table)["ix_refresh_tokens_family_id"] is False


def test_refresh_token_hash_is_unique_and_indexed() -> None:
    table = _table("refresh_tokens")

    assert _index_names(table)["ix_refresh_tokens_token_hash"] is True
    assert "ix_refresh_tokens_user_id" in _index_names(table)


def test_refresh_token_user_fk_cascades_on_delete() -> None:
    column = _table("refresh_tokens").c.user_id
    foreign_keys = list(column.foreign_keys)

    assert column.nullable is False
    assert len(foreign_keys) == 1
    fk: ForeignKey = foreign_keys[0]
    assert fk.target_fullname == "users.id"
    assert fk.ondelete == "CASCADE"


def test_models_are_exported_from_package() -> None:
    assert User.__tablename__ == "users"
    assert RefreshToken.__tablename__ == "refresh_tokens"
