# Data Model: Authentication, Users & Recruiter Demo Login

**Feature**: `001-auth-and-demo-session`  
**Date**: 2026-10-24  
**Database Engine**: PostgreSQL 16+ (Neon Serverless in production, Docker PostgreSQL in local dev)  
**ORM**: SQLAlchemy 2.0 (Async with `AsyncSession` and `Mapped` type annotations)

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    USER ||--o{ REFRESH_TOKEN : "owns"

    USER {
        uuid id PK "UUID v4 primary key"
        varchar(255) email UK "Normalized (lowercase, trimmed), unique, indexed"
        varchar(255) hashed_password "Argon2id hash (never exposed in API)"
        boolean is_demo "False for standard users, True for 1-click demo evaluators"
        timestamptz created_at "UTC creation timestamp"
        timestamptz updated_at "UTC last-updated timestamp"
    }

    REFRESH_TOKEN {
        uuid id PK "UUID v4 primary key"
        uuid user_id FK "References users.id (ON DELETE CASCADE), indexed"
        varchar(64) token_hash UK "SHA-256 hex digest of raw refresh token, unique, indexed"
        timestamptz expires_at "UTC expiration (7d standard, capped at user.created_at + 1h for demo)"
        timestamptz revoked_at "Nullable UTC timestamp when rotated or logged out"
        timestamptz created_at "UTC creation timestamp"
    }
```

---

## 2. Entities & Field Specifications

### 2.1 `User` (`users` table)

Represents an individual actor in Quantis Cloud—either a persistent registered analyst (`is_demo = false`) or a temporary recruiter demo evaluator (`is_demo = true`).

| Column | Type | Nullable | Default | Constraints & Indexes | Description |
|--------|------|----------|---------|-----------------------|-------------|
| `id` | `UUID` | ` NO ` | `uuid4()` | Primary Key | Globally unique identifier for the user. |
| `email` | `VARCHAR(255)` | `NO` | — | `UNIQUE`, `INDEX` (`ix_users_email`) | Normalized email address (trimmed and lowercased before persistence/querying). Demo accounts use `demo-<uuid>@demo.quantis.local`. |
| `hashed_password` | `VARCHAR(255)` | `NO` | — | Non-empty Argon2id string (`$argon2id$...`) | Cryptographic Argon2id password hash. Demo accounts store a locked Argon2id hash of an unrecoverable random secret. |
| `is_demo` | `BOOLEAN` | `NO` | `false` | `INDEX` (`ix_users_is_demo`) | Indicates whether the user is a temporary 1-Click Recruiter Demo account (`true`) or standard account (`false`). |
| `created_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | — | Creation timestamp in UTC. Used to enforce the hard 1-hour TTL (`created_at + 1 hour`) for demo accounts. |
| `updated_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | Auto-updated on row modification | Last modification timestamp in UTC. |

#### Domain Invariants (`User`)
1. **Email Normalization**: Every email input MUST be stripped of leading/trailing whitespace and converted to lowercase (`email.strip().lower()`) prior to validation, uniqueness checks, persistence, or lookup.
2. **Password Confidentiality**: `hashed_password` MUST always begin with `$argon2id$` and MUST NEVER be serialized into Pydantic output models, API responses, or application logs.
3. **Demo Account Isolation**: A `User` with `is_demo = true` MUST NOT be permitted to authenticate via `POST /api/v1/auth/login` (enforced both by an explicit check `if user.is_demo: reject` and by the unrecoverable random password hash).
4. **Demo Hard TTL**: A `User` with `is_demo = true` is valid exclusively while `now_utc < user.created_at + timedelta(hours=1)`. Once `now_utc >= user.created_at + timedelta(hours=1)`, all access token validations and refresh token requests for that user MUST be rejected with `401 Unauthorized`.

---

### 2.2 `RefreshToken` (`refresh_tokens` table)

Represents a revocable long-lived session credential linked to a `User`.

| Column | Type | Nullable | Default | Constraints & Indexes | Description |
|--------|------|----------|---------|-----------------------|-------------|
| `id` | `UUID` | `NO` | `uuid4()` | Primary Key | Unique identifier for the refresh session record. |
| `user_id` | `UUID` | `NO` | — | Foreign Key (`users.id`, `ON DELETE CASCADE`), `INDEX` | Owning user reference. |
| `token_hash` | `VARCHAR(64)` | `NO` | — | `UNIQUE`, `INDEX` (`ix_refresh_tokens_token_hash`) | Hex-encoded SHA-256 hash of the raw opaque refresh token (`secrets.token_urlsafe(48)`). |
| `expires_at` | `TIMESTAMPTZ` | `NO` | — | — | UTC expiration timestamp: `created_at + 7 days` for standard users; `user.created_at + 1 hour` for demo users. |
| `revoked_at` | `TIMESTAMPTZ` | `YES` | `NULL` | — | UTC timestamp set when the token is rotated via `/auth/refresh` or explicitly invalidated via `/auth/logout`. |
| `created_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | — | UTC creation timestamp. |

#### Domain Invariants (`RefreshToken`)
1. **Zero Raw Token Persistence**: Raw refresh tokens MUST NEVER be stored in PostgreSQL; only `SHA-256(raw_token)` is stored in `token_hash`.
2. **Single-Use Rotation**: A `RefreshToken` is valid if and only if:
   - `revoked_at IS NULL`
   - `now_utc < expires_at`
   - If `user.is_demo` is `true`, `now_utc < user.created_at + timedelta(hours=1)`
3. **Immediate Invalidation on Refresh/Logout**: When `POST /api/v1/auth/refresh` succeeds, the presented `RefreshToken` record MUST have `revoked_at = now_utc` persisted in the same transaction that inserts the newly rotated `RefreshToken`. When `POST /api/v1/auth/logout` is called, `revoked_at = now_utc` is set on the matching token record.

---

## 3. State Transitions

### 3.1 Refresh Token Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Active : Issued on /auth/login or /auth/demo or /auth/refresh
    Active --> Rotated (Revoked) : Used once on /auth/refresh (revoked_at = now)
    Active --> LoggedOut (Revoked) : Revoked on /auth/logout (revoked_at = now)
    Active --> Expired : Current UTC time >= expires_at (or demo 1h TTL elapsed)
    Rotated (Revoked) --> [*] : Subsequent reuse rejected with 401
    LoggedOut (Revoked) --> [*] : Subsequent reuse rejected with 401
    Expired --> [*] : Subsequent use rejected with 401
```

### 3.2 Demo User Session Lifecycle

```mermaid
stateDiagram-v2
    [*] --> ActiveDemoSession : POST /api/v1/auth/demo (<= 10 req/hr/IP)
    ActiveDemoSession --> ActiveDemoSession : POST /api/v1/auth/refresh (while now < created_at + 1h)
    ActiveDemoSession --> Terminated : POST /api/v1/auth/logout
    ActiveDemoSession --> HardExpired : Current UTC time >= user.created_at + 1h
    Terminated --> [*]
    HardExpired --> [*] : All API & refresh calls return 401 Unauthorized
```

---

## 4. Validation Rules Summary (Pydantic v2 Schemas)

| Schema | Field | Validation Rules |
|--------|-------|------------------|
| `UserRegisterRequest` | `email` | Valid RFC 5322 / `EmailStr` (`format: email`), normalized via `strip().lower()`, max 255 chars |
| `UserRegisterRequest` | `password` | `str`, `min_length=8`, `max_length=128`, `pattern=r"^(?=.*[A-Za-z])(?=.*\d).{8,128}$"` (must contain at least one letter and one digit; `422` validation failure message sanitized so raw regex is never echoed) |
| `UserLoginRequest` | `email` | Lenient syntactic email (`str`, `max_length=255`, `pattern=r"^[^@\s]{1,64}@[^@\s]+$"`, no `format: email`), normalized via `strip().lower()` so `.local` demo addresses reach credential verification and yield `401 AUTH_INVALID_CREDENTIALS` |
| `UserLoginRequest` | `password` | `str`, `min_length=1`, `max_length=128` |
| `RefreshRequest` | `refresh_token` | Non-empty `str` (`min_length=16`, `max_length=256`) |
| `LogoutRequest` | `refresh_token` | Non-empty `str` (`min_length=16`, `max_length=256`) |
| `UserResponse` | `id`, `email`, `is_demo`, `created_at`, `updated_at` | Read-only profile; strictly excludes `hashed_password` |
| `TokenResponse` | `access_token`, `refresh_token`, `token_type`, `expires_in`, `user` | `token_type="bearer"`, `expires_in` in seconds (`900` default for 15m access token), includes `UserResponse` |
