# Data Model & Migration Strategy: Feature 008 — Session Security & Password Management

**Branch**: `feat/008-session-security-and-password-management` | **Date**: 2026-12-23 | **Migration**: `0006_session_security` (down_revision: `0005_vertex_daily_usage`)

## 1. Schema Changes (Expand-Only)

CD runs `alembic upgrade head` while the previous Cloud Run revision still serves 100% of production traffic (Constitution Principle VI / `specs/domain.md` §2.9). Every column addition below is strictly **expand-only** and passes `backend/tests/unit/test_migration_safety.py` without `# migration-safety: allow-contract`:

### Table `users`
| Column | SQL Type | Constraints | Default | Backward Compatibility |
| :--- | :--- | :--- | :--- | :--- |
| `token_version` | `INTEGER` | `NOT NULL`, `CHECK (token_version >= 0)` | `server_default=text("0")` | PostgreSQL 11+ adds `NOT NULL DEFAULT 0` as a metadata-only operation (no table rewrite, brief `ACCESS EXCLUSIVE` metadata lock). Previous API revision inserts omit `token_version` and receive `0` automatically. |

### Table `refresh_tokens`
| Column | SQL Type | Constraints | Default | Backward Compatibility |
| :--- | :--- | :--- | :--- | :--- |
| `family_id` | `UUID` | `NULL` | `NULL` | Nullable column; previous API revision inserts omit it (`NULL`). Indexed (`ix_refresh_tokens_family_id`) for `O(log n)` family revocation on replay. |
| `session_expires_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | Nullable column; previous API revision inserts omit it (`NULL`). Application treats `NULL` as `created_at + MAX_SESSION_LIFETIME_DAYS`. |

## 2. Indexes & Constraints

- `ck_users_token_version_non_negative`: `CHECK (token_version >= 0)` on `users`.
- `ix_refresh_tokens_family_id`: B-tree index on `refresh_tokens (family_id)` — supports fast `UPDATE refresh_tokens SET revoked_at = :now WHERE family_id = :fid AND revoked_at IS NULL` during replay detection without scanning the table.
- Existing index `ix_refresh_tokens_user_id` already supports fast bulk revocation (`UPDATE refresh_tokens SET revoked_at = :now WHERE user_id = :uid AND revoked_at IS NULL`) on `change-password` and `logout-all`.

## 3. SQLAlchemy 2.0 Model Updates

### `backend/app/models/user.py`
```python
token_version: Mapped[int] = mapped_column(
    Integer, default=0, server_default=text("0"), nullable=False
)
```
Plus table check constraint `CheckConstraint("token_version >= 0", name="ck_users_token_version_non_negative")` (or named via metadata convention).

### `backend/app/models/refresh_token.py`
```python
family_id: Mapped[uuid.UUID | None] = mapped_column(
    Uuid(as_uuid=True), nullable=True, index=True, default=None
)
session_expires_at: Mapped[datetime | None] = mapped_column(
    DateTime(timezone=True), nullable=True, default=None
)
```
*(Match existing `backend/app/models/base.py` UUID mapping style — `Mapped[uuid.UUID | None]` uses the metadata's native `UUID` type cleanly in SQLAlchemy 2.0.)*

## 4. Exact Alembic Migration (`0006_session_security.py`)

```python
revision: str = "0006_session_security"
down_revision: str | None = "0005_vertex_daily_usage"

def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "token_version",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_users_token_version_non_negative",
        "users",
        "token_version >= 0",
    )
    op.add_column("refresh_tokens", sa.Column("family_id", sa.Uuid(), nullable=True))
    op.create_index(op.f("ix_refresh_tokens_family_id"), "refresh_tokens", ["family_id"])
    op.add_column(
        "refresh_tokens",
        sa.Column("session_expires_at", sa.DateTime(timezone=True), nullable=True),
    )

def downgrade() -> None:
    op.drop_column("refresh_tokens", "session_expires_at")
    op.drop_index(op.f("ix_refresh_tokens_family_id"), table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "family_id")
    op.drop_constraint("ck_users_token_version_non_negative", "users", type_="check")
    op.drop_column("users", "token_version")
```

## 5. Neon Least-Privilege Compatibility

`quantis_app` (production runtime role) already holds `SELECT, INSERT, UPDATE, DELETE` on `users` and `refresh_tokens` (table-level grants cover newly added columns automatically!). No Neon `GRANT` changes are required.

## 6. Concurrency & Locking Invariants

- **`refresh_session`**: Locks the presented `RefreshToken` row via `SELECT ... FOR UPDATE`. On replay (`row.revoked_at is not None`), issues `UPDATE refresh_tokens SET revoked_at = :now WHERE family_id = :fid AND revoked_at IS NULL RETURNING id` and commits **before** raising `AppError(AUTH_TOKEN_REVOKED)` so the family revocation is never rolled back!
- **`logout_all_sessions` & `change_password`**: Lock the `User` row via `SELECT ... FOR UPDATE` (`populate_existing=True`), increment `user.token_version += 1`, update `hashed_password` (if `change_password`), and bulk-revoke all active `RefreshToken` rows (`WHERE user_id = :uid AND revoked_at IS NULL`) inside a single atomic transaction.
- **Rollback**: If a candidate Cloud Run smoke check fails after `alembic upgrade head`, the previous live revision continues operating seamlessly because all three new columns have safe defaults (`0` / `NULL`).
