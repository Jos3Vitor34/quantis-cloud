# Feature Specification: Session Security, Global Revocation & Password Management

**Feature Branch**: `feat/008-session-security-and-password-management`  
**Created**: 2026-12-23  
**Status**: Ready for Execution (`agy` — 2026-12-23)  
**API / Schema Impact**: Adds 2 operations (`POST /api/v1/auth/change-password`, `POST /api/v1/auth/logout-all` -> **21 operations** total), 1 schema (`ChangePasswordRequest`), and 1 `ErrorCode` (`AUTH_DEMO_FORBIDDEN` -> **19 codes** total). Adds 1 expand-only Alembic migration (`0006_session_security`: `users.token_version`, `refresh_tokens.family_id`, `refresh_tokens.session_expires_at`). Builder MUST run `python -m scripts.sync_openapi_docs`.

## Overview

Close Item 3 from the 2026-12-23 security audit (plus the deferred `family_id` refresh-token replay defense from `GEMINI.md` §6) so compromised accounts can be recovered immediately and stolen sessions can never be renewed indefinitely:

1. **Absolute Maximum Session Lifetime (US1)**: Bound every standard session to an immutable `session_expires_at` ceiling (`MAX_SESSION_LIFETIME_DAYS`, default `30` days) carried across every `/auth/refresh` rotation so a stolen refresh token can never extend a session forever.
2. **Refresh-Token Family Replay Revocation (US2)**: Link every rotation chain under a shared `family_id`; replaying any already-revoked refresh token immediately revokes all still-active sibling tokens in that family and emits a structured security alert event.
3. **Sign Out of All Devices & Immediate Access-JWT Revocation (US3)**: Add `POST /api/v1/auth/logout-all` backed by an integer `users.token_version` counter embedded as `"ver"` in access JWTs, immediately invalidating both refresh tokens and active 15-minute access JWTs across every device with **zero extra DB queries** per authenticated request and zero sub-second clock-skew bugs.
4. **Password Rotation with Automatic Other-Device Eviction (US4)**: Add `POST /api/v1/auth/change-password` for standard users (`is_demo = false`), verifying `current_password`, updating the Argon2id hash, bumping `token_version`, revoking all prior refresh tokens, resetting the per-account failed-login bucket, and returning a fresh `TokenResponse` for the current session.
5. **Bilingual Account Security Panel in Frontend (US5)**: Expose "Account security" / "Segurança da conta" in the Workspace (`SlideOver`) for standard users (`is_demo = false`) with Change Password and Sign Out of All Devices controls in both English and Portuguese.

---

## User Stories & Acceptance Criteria

### US1 — Absolute Maximum Session Lifetime Across Rotations (Priority: P1)
As a security operator, I want standard sessions to expire hard after `MAX_SESSION_LIFETIME_DAYS` (`30` days default) regardless of how often `/auth/refresh` is called, so a stolen refresh token cannot remain valid indefinitely.

- **AC-1.1 (Configuration)**: Add `MAX_SESSION_LIFETIME_DAYS: int = Field(default=30, gt=0)` to `Settings` and `.env.example`, with a model validator asserting `MAX_SESSION_LIFETIME_DAYS >= REFRESH_TOKEN_EXPIRE_DAYS`.
- **AC-1.2 (Immutable ceiling on login and rotation)**:
  - On `POST /api/v1/auth/login` (and `POST /api/v1/auth/change-password`), the newly persisted `RefreshToken` sets `session_expires_at = now + timedelta(days=MAX_SESSION_LIFETIME_DAYS)` and `expires_at = min(now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS), session_expires_at)`.
  - On `POST /api/v1/auth/demo`, `session_expires_at = user.created_at + timedelta(minutes=DEMO_SESSION_TTL_MINUTES)` (preserving the hard 1-hour demo TTL).
  - On `POST /api/v1/auth/refresh`, the newly issued `RefreshToken` MUST inherit the exact immutable `session_expires_at` from the presented token (falling back to `row.created_at + timedelta(days=MAX_SESSION_LIFETIME_DAYS)` for legacy pre-0006 rows where `session_expires_at IS NULL`).
- **AC-1.3 (Clamping and rejection at expiry)**:
  - When `now >= effective_session_expires_at`, `POST /api/v1/auth/refresh` MUST reject with `401 Unauthorized` (`AUTH_TOKEN_EXPIRED`, `log_user_id=user.id`) without revoking or issuing any new token.
  - When `0 < remaining < REFRESH_TOKEN_EXPIRE_DAYS`, the rotated `RefreshToken.expires_at` MUST be clamped to `effective_session_expires_at`, and when `0 < remaining < ACCESS_TOKEN_EXPIRE_MINUTES`, the issued `access_token` lifetime (`expires_in`) MUST be clamped to `remaining`.

### US2 — Refresh-Token Family Replay Revocation (Priority: P1)
As a user whose refresh token was stolen and rotated by an attacker (or whose old rotated token is replayed), I want replaying any revoked refresh token to immediately revoke every active token in that login chain so the compromised session is cut off.

- **AC-2.1 (Family assignment and inheritance)**:
  - Every initial login (`/auth/login`, `/auth/demo`, and fresh session from `/auth/change-password`) assigns a new `family_id = uuid.uuid4()`.
  - Every `/auth/refresh` rotation preserves `family_id = row.family_id or uuid.uuid4()`.
  - Two independent logins by the same user (e.g., laptop + phone) receive distinct `family_id` values.
- **AC-2.2 (Replay revokes active siblings in the same family only)**:
  - When `POST /api/v1/auth/refresh` locks `row` (`SELECT ... FOR UPDATE`) and detects `row.revoked_at is not None`:
    - If `row.family_id is not None`, it MUST execute `UPDATE refresh_tokens SET revoked_at = :now WHERE family_id = :fid AND revoked_at IS NULL`, commit the transaction, emit `auth.refresh.family_revoked` (`WARNING`, `user_id=row.user_id`, `ip_hash`) if at least one active sibling row was revoked, emit `auth.refresh.failed` (`WARNING`, `reason="token_revoked"`, `user_id=row.user_id`, `ip_hash`), and return `401 AUTH_TOKEN_REVOKED`.
    - Active tokens belonging to **other** `family_id` chains of the same user MUST remain untouched.
  - Legacy rows with `family_id IS NULL` continue to reject with `401 AUTH_TOKEN_REVOKED` without failing.

### US3 — Sign Out of All Devices & Immediate Access-JWT Revocation (Priority: P1)
As a user who suspects unauthorized access to my account, I want a "Sign out of all devices" endpoint (`POST /api/v1/auth/logout-all`) that immediately invalidates both refresh tokens and active 15-minute access JWTs across every device without waiting for JWT expiry.

- **AC-3.1 (`users.token_version` & JWT `"ver"` claim)**:
  - `User.token_version` defaults to `0` (`INTEGER NOT NULL DEFAULT 0`, expand-only migration `0006`).
  - `create_access_token` embeds `"ver": token_version` (default `0`).
  - `decode_access_token` reads optional `"ver"` (defaulting to `0` if omitted for rolling-deploy compatibility with pre-008 tokens; rejecting non-int or `bool` values as `TokenInvalidError`).
  - `get_current_user` (which already loads `User` by PK) MUST reject any token where `claims.ver != user.token_version` with `401 Unauthorized` (`AUTH_TOKEN_REVOKED`, `WWW-Authenticate: Bearer`).
- **AC-3.2 (`POST /api/v1/auth/logout-all`)**:
  - Requires `BearerAuth` (`Depends(get_current_user)`). Intentionally **not** rate-limited.
  - Atomically locks the `User` row (`SELECT ... FOR UPDATE`), increments `user.token_version += 1`, sets `revoked_at = now_utc` on all unrevoked `RefreshToken` rows for `user.id`, commits, emits `auth.logout_all.succeeded` (`INFO`, `user_id`, `ip_hash`), and returns `200 OK` (`MessageResponse(message="All sessions terminated successfully.")`).
  - Immediately after `logout-all`, every previously issued `access_token` (including the caller's) gets `401 AUTH_TOKEN_REVOKED` on `/auth/me` (and any protected route), and every previously issued `refresh_token` gets `401 AUTH_TOKEN_REVOKED` on `/auth/refresh`.
  - Signing in again immediately (even within the same second!) issues an `access_token` with the new `token_version` that works immediately.
  - Other users' sessions are completely unaffected.

### US4 — Password Change with Automatic Eviction of Other Devices (Priority: P1)
As a standard user (`is_demo = false`), I want to change my password (`POST /api/v1/auth/change-password`) so that my old password stops working, every other device's access JWTs and refresh tokens are revoked immediately, and my current device seamlessly receives fresh session credentials.

- **AC-4.1 (Contract, validation & rate limit)**:
  - `POST /api/v1/auth/change-password` requires `BearerAuth` and body `ChangePasswordRequest` (`extra="forbid"`): `current_password` (`1..128` chars) and `new_password` (`8..128` chars, `^(?=.*[A-Za-z])(?=.*\d).{8,128}$`).
  - Rate-limited per client network (`PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR`, default `5`/hour/IPv4 or IPv6 `/64`, `429 AUTH_RATE_LIMITED` + `Retry-After`, emitting `rate_limit.rejected` with `limiter="password_change"`).
  - `PATTERN_MISMATCH_MESSAGES` in `main.py` maps `"new_password"` to `"Must contain at least one letter and one number."` (never exposing the regex).
- **AC-4.2 (Demo account & credential guards)**:
  - Demo users (`user.is_demo == true`) MUST be rejected with `403 Forbidden` (`AUTH_DEMO_FORBIDDEN`, detail `"Demo accounts cannot change passwords."`), emitting `auth.password_change.failed` (`WARNING`, `reason="demo_account"`, `user_id`, `ip_hash`).
  - Wrong `current_password` MUST be rejected with `403 Forbidden` (`AUTH_INVALID_CREDENTIALS`, detail `"Current password is incorrect."`) — using `403` (never `401`) so authenticated clients do not trigger JWT refresh loops — emitting `auth.password_change.failed` (`WARNING`, `reason="invalid_credentials"`, `user_id`, `ip_hash`).
  - Identical `new_password == current_password` (checked only **after** `current_password` verifies) MUST return `422 Unprocessable Content` (`VALIDATION_ERROR`, detail `"New password must differ from the current password."`).
- **AC-4.3 (Atomic password update, global revocation & fresh session)**:
  - Uses `_run_password_op` for both `verify_password` and `hash_password` (respecting `MAX_CONCURRENT_PASSWORD_OPS = 2` and `429` saturation guard).
  - Inside one transaction locking `User` (`SELECT ... FOR UPDATE`): updates `user.hashed_password`, increments `user.token_version += 1`, revokes all existing unrevoked `RefreshToken` rows for `user.id`, inserts a brand-new `RefreshToken` (new `family_id`, fresh `session_expires_at`), commits, resets the account's failed-login bucket (`reset_failed_login_attempts`), emits `auth.password_change.succeeded` (`INFO`, `user_id`, `ip_hash`), and returns `200 OK` with `TokenResponse` (carrying `ver = user.token_version`).
  - Old password fails `/auth/login`; new password succeeds; prior devices' access JWTs and refresh tokens fail with `401 AUTH_TOKEN_REVOKED`; the returned `TokenResponse` works immediately on `/auth/me` and `/auth/refresh`.

### US5 — Bilingual Account Security Panel in Frontend (Priority: P2)
As a standard user in the Quantis Cloud web app (English or Portuguese), I want an "Account security" / "Segurança da conta" panel in the Workspace where I can change my password or sign out of all devices cleanly.

- **AC-5.1 (Types, API client & AuthContext)**:
  - Add `AUTH_DEMO_FORBIDDEN` to `ErrorCode` (`frontend/src/types/auth.ts`), `KNOWN_ERROR_CODES` (`authApi.ts`), and localized messages in `describeError.ts` / `en.ts` / `ptBR.ts`.
  - Add `ChangePasswordRequest`, `changePassword(accessToken, body)` and `logoutAllSessions(accessToken)` to `authApi.ts`.
  - Update `AuthContext`:
    - Immediately clear local session on `401 AUTH_TOKEN_REVOKED` (in addition to `AUTH_DEMO_SESSION_EXPIRED`) without making a wasted `/auth/refresh` attempt.
    - Expose `changePassword(payload: ChangePasswordRequest): Promise<void>` (uses `authorizedRequest`, updates in-memory `session` with returned `TokenResponse`).
    - Expose `signOutAll(): Promise<void>` (uses `authorizedRequest` to call `POST /api/v1/auth/logout-all`, then clears local `session`).
- **AC-5.2 (Account Security UI)**:
  - Visible in `WorkspacePage` for standard users (`!session.user.is_demo`); hidden for demo users.
  - Opens a `SlideOver` panel with:
    - **Change Password** form (`current_password`, `new_password`, `confirm_new_password`, client-side validation matching password policy + confirmation match + distinct from current password, inline success banner and error alerts).
    - **Sign Out of All Devices** section with clear explanation and action button that signs out everywhere and returns to `/login`.
  - 100% localized in both `en.ts` and `ptBR.ts`, covered by Vitest unit/component tests.

---

## Functional Requirements
- **FR-001**: Author expand-only Alembic migration `0006_session_security` (down_revision `0005_vertex_daily_usage`) adding `users.token_version` (`INTEGER NOT NULL DEFAULT 0`), `refresh_tokens.family_id` (`UUID`, nullable, indexed), and `refresh_tokens.session_expires_at` (`TIMESTAMPTZ`, nullable); verified by `test_migration_safety.py` and `test_migrations.py`.
- **FR-002**: Add `MAX_SESSION_LIFETIME_DAYS` (`30`, `>= REFRESH_TOKEN_EXPIRE_DAYS`) and `PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR` (`5`, `> 0`) to `Settings` and `.env.example`, and wire `app.state.password_change_rate_limiter` in `main.py`.
- **FR-003**: Embed `"ver"` in `create_access_token`, decode optional `"ver"` (default `0`) in `decode_access_token`, and enforce `claims.ver == user.token_version` in `get_current_user`.
- **FR-004**: Enforce `session_expires_at` ceiling, clamping, and `family_id` replay revocation in `auth_service.py` (`issue_token_pair`, `refresh_session`).
- **FR-005**: Add `ErrorCode.AUTH_DEMO_FORBIDDEN`, `ChangePasswordRequest`, `auth_service.change_password`, `auth_service.logout_all_sessions`, `POST /api/v1/auth/change-password`, and `POST /api/v1/auth/logout-all` with full `app.security` structured audit logging.
- **FR-006**: Add `backend/tests/contract/test_session_security_openapi.py` for 21-operation / 19-`ErrorCode` whole-API parity against `specs/008-session-security-and-password-management/contracts/openapi.yaml`, narrow historical `test_auth_openapi.py` and `test_operational_hardening_openapi.py` subset checks, and sync `backend/app/openapi_docs.json` via `python -m scripts.sync_openapi_docs`.
- **FR-007**: Implement Frontend Account Security panel, `AuthContext` methods, `AUTH_DEMO_FORBIDDEN` handling, EN/pt-BR copy, and Vitest tests.

## Success Criteria
- **SC-001**: Expand-only migration `0006_session_security` passes `test_migration_safety.py` without annotation and upgrades/downgrades cleanly in `test_migrations.py`.
- **SC-002**: Standard refresh chains cannot renew past `MAX_SESSION_LIFETIME_DAYS` (`401 AUTH_TOKEN_EXPIRED`); replaying any revoked refresh token revokes all active siblings in that `family_id` while leaving unrelated sessions intact.
- **SC-003**: `POST /api/v1/auth/logout-all` immediately invalidates every active access JWT (`401 AUTH_TOKEN_REVOKED`) and refresh token for that user across all devices, including within the same wall-clock second.
- **SC-004**: `POST /api/v1/auth/change-password` rotates the password, revokes all prior access JWTs and refresh tokens, returns working fresh credentials for the caller, blocks demo accounts (`403 AUTH_DEMO_FORBIDDEN`), rejects wrong current passwords (`403 AUTH_INVALID_CREDENTIALS`), rejects identical passwords (`422`), and enforces the per-network rate limit (`429`).
- **SC-005**: All backend gates (`pytest -v`, coverage `>= 93%`, `ruff check .`, `ruff format --check .`, `mypy app tests`) and frontend gates (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`, `npm run build`) pass.
