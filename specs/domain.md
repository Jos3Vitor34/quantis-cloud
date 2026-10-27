# Quantis Cloud — Canonical Domain Specification (`specs/domain.md`)

**Status**: Active | **Single Source of Truth**: Domain Entities & Business Invariants  
**Last Updated**: 2026-10-24 (Feature `001-auth-and-demo-session`)

---

## 1. Domain Overview

Quantis Cloud is a serverless SaaS platform on Google Cloud Platform (GCP) for deterministic statistical spreadsheet auditing and AI-assisted financial reporting. This document defines the canonical domain entities, invariants, and business logic rules that govern all backend models (`SQLAlchemy 2.0`), API schemas (`Pydantic v2`), and frontend TypeScript interfaces.

---

## 2. Core Entities

### 2.1 `User` (`users`)

Represents an authenticated actor in Quantis Cloud—either a persistent registered financial analyst (`is_demo = false`) or a temporary 1-Click Recruiter Demo evaluator (`is_demo = true`).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|-----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Globally unique identifier for the user. |
| `email` | `EmailAddress` | `VARCHAR(255)` (`UNIQUE`, `INDEX`) | Yes | — | Normalized (trimmed, lowercased) email address. Demo sessions generate `demo-<uuid>@demo.quantis.local`. |
| `hashed_password` | `Argon2idHash` | `VARCHAR(255)` | Yes | — | Non-reversible Argon2id password hash (`$argon2id$...`). Never exposed in API responses or logs. |
| `is_demo` | `Boolean` | `BOOLEAN` (`INDEX`) | Yes | `false` | `true` for temporary 1-Click Recruiter Demo accounts; `false` for registered standard accounts. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Account creation timestamp in UTC. |
| `updated_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Last modification timestamp in UTC. |

#### `User` Business Invariants
1. **Email Normalization**: All email addresses MUST be stripped of leading/trailing whitespace and converted to lowercase prior to validation, uniqueness checks, persistence, or lookup.
2. **Password Hashing & Confidentiality**: Plaintext passwords MUST be between 8 and 128 characters (containing at least one letter and one digit) and hashed exclusively with Argon2id (`pwdlib[argon2]`). `hashed_password` MUST NEVER leave the persistence/service boundary.
3. **Recruiter Demo Session TTL & Isolation**:
   - Demo users (`is_demo = true`) have a hard session Time-To-Live (TTL) of **1 hour** from `user.created_at`.
   - Once `now_utc >= user.created_at + 1 hour`, all access token validations and session refresh attempts for that demo user MUST be denied (`401 Unauthorized`).
   - Demo users MUST NOT authenticate via standard email/password login (`POST /api/v1/auth/login`).
   - Demo users unlock read-only preloaded sample `AuditJob` and `Anomaly` datasets via the `is_demo = true` attribute/JWT claim without duplicating sample database rows per login.

---

### 2.2 `RefreshToken` (`refresh_tokens`)

Represents a revocable long-lived session credential linked to a `User` to support single-use token rotation and explicit logout.

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|-----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Unique identifier for the refresh session record. |
| `user_id` | `UUID` | `UUID` (FK -> `users.id`, `ON DELETE CASCADE`, `INDEX`) | Yes | — | Reference to the owning `User`. |
| `token_hash` | `SHA256Hex` | `VARCHAR(64)` (`UNIQUE`, `INDEX`) | Yes | — | Hex-encoded SHA-256 digest of the opaque refresh token (`secrets.token_urlsafe(48)`). |
| `expires_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | — | UTC expiration (`created_at + 7 days` for standard users; `user.created_at + 1 hour` for demo users). |
| `revoked_at` | `TimestampUTC?` | `TIMESTAMPTZ` (Nullable) | No | `NULL` | UTC timestamp set when rotated via `/auth/refresh` or revoked via `/auth/logout`. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Creation timestamp in UTC. |

#### `RefreshToken` Business Invariants
1. **Hash-Only Storage**: Raw refresh tokens MUST NEVER be stored in persistent storage; only `SHA-256(raw_token)` is persisted in `token_hash`.
2. **Single-Use Rotation**: Presenting a valid `refresh_token` to `POST /api/v1/auth/refresh` MUST atomically mark `revoked_at = now_utc` on the used token record and issue a brand-new `RefreshToken` record and `access_token`.
3. **Replay & Revocation Rejection**: Any `RefreshToken` where `revoked_at IS NOT NULL`, `now_utc >= expires_at`, or (for `user.is_demo == true`) `now_utc >= user.created_at + 1 hour` MUST be rejected with `401 Unauthorized`.

---

### 2.3 Downstream Entities (Reserved for Subsequent Features)

- **`AuditJob`**: Represents an asynchronous spreadsheet audit job (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`) linked to `User`, including preloaded read-only sample jobs visible when `user.is_demo == true`.
- **`Anomaly`**: Represents a deterministic statistical or structural anomaly detected in a spreadsheet (`DUPLICATE`, `MISSING_VALUE`, `OUTLIER_ZSCORE`, `OUTLIER_IQR`, `FORMULA_INJECTION`).
- **`WebhookLog`**: Represents outbound `httpx` webhook delivery attempts and status records upon audit completion.
