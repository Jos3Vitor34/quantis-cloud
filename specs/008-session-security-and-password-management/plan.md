# Implementation Plan: Feature 008 — Session Security, Global Revocation & Password Management

**Branch**: `feat/008-session-security-and-password-management` | **Date**: 2026-12-23 | **Spec**: `specs/008-session-security-and-password-management/spec.md`

## Summary

Full-stack session security and account recovery hardening across PostgreSQL/Alembic, FastAPI, OpenAPI, and React (EN/pt-BR):
1. **Expand-only migration `0006_session_security`** adding `users.token_version`, `refresh_tokens.family_id`, and `refresh_tokens.session_expires_at`.
2. **JWT `"ver"` claim & zero-extra-query immediate revocation** in `security.py` and `deps.py`.
3. **Immutable `session_expires_at` (`30` days default) & `family_id` replay revocation** in `auth_service.py`.
4. **New endpoints `POST /api/v1/auth/logout-all` and `POST /api/v1/auth/change-password`** with `AUTH_DEMO_FORBIDDEN`, per-network rate limiting on password changes, and structured `app.security` audit logging.
5. **Account Security `SlideOver` panel** in `frontend/` (`WorkspacePage`, `AuthContext`, `authApi`, `describeError`, EN/pt-BR i18n, Vitest).

## Constitution Check

| Principle | Status | Notes |
| :--- | :--- | :--- |
| I. Strict English & Code Quality | PASS | 100% English repository artifacts; pt-BR product copy strictly inside `frontend/src/i18n/ptBR.ts`. `ruff`, `mypy`, `pytest --cov=app` (`>= 93%`), `eslint`, `tsc --noEmit`, `vitest`. |
| II. Contract-First SDD | PASS | `specs/domain.md` and `specs/openapi.yaml` (21 operations, 19 error codes) updated first; `specs/008-.../contracts/openapi.yaml` mirrors canonical spec byte-identically; `openapi_docs.json` synced. |
| III. Red-Green-Refactor TDD | PASS | Every backend user story and migration starts with failing tests before implementation. |
| IV. Role Separation | PASS | `agy` authored `specs/`; `claude` implements `backend/` and `frontend/`. |
| V. Security by Design | PASS | Zero sub-second JWT revocation races (`token_version`), immediate refresh-family revocation on replay, bounded session lifetime, Argon2id semaphore respected on password rotation, `403` vs `401` distinction prevents client refresh loops, zero-PII audit logs. |
| VI. GCP FinOps (< $10/mo) | PASS | Zero new cloud services, zero Redis, zero extra DB queries on authenticated requests, expand-only migration compatible with live Neon `quantis_app` role. |

## Technical Design

### 1. Migration & Models (`US1`–`US3`)
- `backend/alembic/versions/0006_session_security.py`: exact expand-only DDL from `data-model.md` (passes `test_migration_safety.py`).
- `backend/app/models/user.py`: add `token_version: Mapped[int]` (`Integer`, `default=0`, `server_default=text("0")`, `nullable=False`, `CheckConstraint("token_version >= 0")`).
- `backend/app/models/refresh_token.py`: add `family_id: Mapped[uuid.UUID | None]` (`nullable=True`, `index=True`) and `session_expires_at: Mapped[datetime | None]` (`DateTime(timezone=True)`, `nullable=True`).

### 2. Configuration & Rate Limiting (`US1`, `US4`)
- `backend/app/core/config.py` & `.env.example`:
  - `MAX_SESSION_LIFETIME_DAYS: int = Field(default=30, gt=0)`
  - `PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR: int = Field(default=5, gt=0)`
  - Add `@model_validator(mode="after")` ensuring `self.MAX_SESSION_LIFETIME_DAYS >= self.REFRESH_TOKEN_EXPIRE_DAYS`.
- `backend/app/core/rate_limit.py`:
  - `PASSWORD_CHANGE_RATE_LIMIT_WINDOW_SECONDS = 3600`
  - `enforce_password_change_rate_limit(request: Request) -> None` using `request.app.state.password_change_rate_limiter` (`limiter_name="password_change"`, `ErrorCode.AUTH_RATE_LIMITED`, detail `"Too many password change attempts. Try again later."`).
- `backend/app/main.py`:
  - Instantiate `app.state.password_change_rate_limiter` in `create_app()`.
  - Add `"new_password": "Must contain at least one letter and one number."` to `PATTERN_MISMATCH_MESSAGES`.

### 3. JWT `"ver"` Claim & Immediate Revocation (`US3`)
- `backend/app/core/security.py`:
  - Add `ver: int = 0` field to `AccessTokenClaims`.
  - Add `token_version: int = 0` kwarg to `create_access_token(...)` and include `"ver": token_version` in the JWT payload.
  - In `decode_access_token(token)`: read `raw_ver = payload.get("ver", 0)`. Validate `isinstance(raw_ver, int) and not isinstance(raw_ver, bool) and raw_ver >= 0`, else raise `TokenInvalidError`. Pass `ver=raw_ver` into `AccessTokenClaims`.
- `backend/app/api/deps.py`:
  - After loading `user = await session.get(User, claims.sub)` and checking `user is None`:
    ```python
    if claims.ver != user.token_version:
        raise unauthorized(ErrorCode.AUTH_TOKEN_REVOKED, "Access token has been revoked.")
    ```
  - Check `claims.ver != user.token_version` **before** demo expiry (or after demo expiry — wait: checking demo expiry first preserves `AUTH_DEMO_SESSION_EXPIRED` once the 1-hour demo window elapses, while an active demo user who calls `logout-all` gets `AUTH_TOKEN_REVOKED`!).

### 4. Session Lifetime, Family Replay Revocation & Password/Logout-All Services (`US1`–`US4`)
- `backend/app/core/exceptions.py`:
  - Insert `AUTH_DEMO_FORBIDDEN = "AUTH_DEMO_FORBIDDEN"` right after `AUTH_RATE_LIMITED` (matches `specs/openapi.yaml` enum order!).
- `backend/app/schemas/auth.py`:
  - Add `ChangePasswordRequest(_StrictModel)` with `model_config = ConfigDict(extra="forbid", regex_engine="python-re")`:
    - `current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)`
    - `new_password: str = Field(min_length=8, max_length=PASSWORD_MAX_LENGTH, pattern=r"^(?=.*[A-Za-z])(?=.*\d).{8,128}$")`
- `backend/app/services/auth_service.py`:
  - **`new_demo_refresh_token`**: sets `family_id = uuid.uuid4()`, `session_expires_at = now + remaining`, `expires_at = now + remaining`.
  - **`new_refresh_token(user, *, now, family_id=None, session_expires_at=None)`**:
    - For demo users: delegates to `new_demo_refresh_token` (preserving `family_id` if passed on rotation).
    - For standard users:
      - `effective_family = family_id or uuid.uuid4()`
      - `effective_ceiling = session_expires_at or (now + timedelta(days=settings.MAX_SESSION_LIFETIME_DAYS))`
      - `remaining = effective_ceiling - now` -> if `<= timedelta(0)`, raise `AppError(ErrorCode.AUTH_TOKEN_EXPIRED, "Session maximum lifetime has expired. Please sign in again.", log_user_id=user.id)`.
      - `refresh_lifetime = min(timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS), remaining)`
      - Create `RefreshToken(user_id=user.id, token_hash=hash_refresh_token(raw), family_id=effective_family, session_expires_at=effective_ceiling, expires_at=now + refresh_lifetime)`.
  - **`issue_token_pair(user, *, now, family_id=None, session_expires_at=None)`**:
    - Computes `access_lifetime`:
      - Demo: `demo_access_lifetime(user, now=now)`
      - Standard: `min(timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES), effective_ceiling - now)` (guarded `> 0`)
    - Calls `create_access_token(..., token_version=user.token_version, expires_in=access_lifetime, now=now)`.
  - **`refresh_session`**:
    - On `row.revoked_at is not None`:
      - If `row.family_id is not None`: execute `UPDATE refresh_tokens SET revoked_at = issued_at WHERE family_id = row.family_id AND revoked_at IS NULL RETURNING id`, commit, and record `family_revoked_count = len(revoked_ids)` (e.g., via an internal flag/attribute on `AppError` or a small helper so the endpoint emits `auth.refresh.family_revoked` when `family_revoked_count > 0`, followed by `auth.refresh.failed` `reason="token_revoked"`!).
      - Raise `AppError(ErrorCode.AUTH_TOKEN_REVOKED, "Refresh token has been revoked.", log_user_id=row.user_id)`.
    - Compute `effective_ceiling = row.session_expires_at or (row.created_at + timedelta(days=settings.MAX_SESSION_LIFETIME_DAYS))` (for standard users; demo users still check `_remaining_demo_time` first!).
    - If `not user.is_demo and issued_at >= effective_ceiling`: raise `AppError(ErrorCode.AUTH_TOKEN_EXPIRED, "Session maximum lifetime has expired. Please sign in again.", log_user_id=user.id)`.
    - If `issued_at >= row.expires_at`: raise `AppError(ErrorCode.AUTH_TOKEN_EXPIRED, "Refresh token has expired.", log_user_id=user.id)`.
    - Pass `family_id=row.family_id or uuid.uuid4()` and `session_expires_at=effective_ceiling` to `issue_token_pair(user, now=issued_at, ...)`.
  - **`logout_all_sessions(session, user_id, *, now=None)`**:
    - Lock user with `select(User).where(User.id == user_id).with_for_update()` (`populate_existing=True`).
    - Increment `locked_user.token_version += 1`.
    - Execute `update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)).values(revoked_at=issued_at)`.
    - Commit.
  - **`change_password(session, user, payload, *, now=None)`**:
    - If `user.is_demo`: raise `AppError(ErrorCode.AUTH_DEMO_FORBIDDEN, "Demo accounts cannot change passwords.", status_code=403, log_user_id=user.id)`.
    - Verify `payload.current_password` against `user.hashed_password` via `_run_password_op(verify_password, ...)` **before** taking any DB write lock (so Argon2id CPU never holds a PostgreSQL row lock!). If invalid: raise `AppError(ErrorCode.AUTH_INVALID_CREDENTIALS, "Current password is incorrect.", status_code=403, log_user_id=user.id)`.
    - If `payload.new_password == payload.current_password`: raise `AppError(ErrorCode.VALIDATION_ERROR, "New password must differ from the current password.", status_code=422)`.
    - Compute `new_hash = await _run_password_op(hash_password, payload.new_password)` **before** taking the DB row lock!
    - Lock `User` row with `SELECT ... FOR UPDATE` (`populate_existing=True`), re-verify `locked_user.hashed_password == user.hashed_password`? Wait: if two concurrent `change-password` requests raced with the same `current_password`, locking `User` and checking `locked_user.hashed_password == original_hash` (raising `403 AUTH_INVALID_CREDENTIALS` if already rotated!) guarantees strict linearizability with zero lock-holding during Argon2id!
    - Update `locked_user.hashed_password = new_hash`, `locked_user.token_version += 1`, revoke all unrevoked `RefreshToken` rows for `locked_user.id`, call `issue_token_pair(locked_user, now=issued_at)` (fresh `family_id` & `session_expires_at`), add new refresh row, commit, and return `TokenResponse`.

### 5. Endpoints & Security Audit Logging (`US3`, `US4`)
- `backend/app/api/v1/endpoints/auth.py`:
  - `POST /logout-all` (`operation_id="logoutAllSessions"`, no rate-limit dependency, `Depends(get_current_user)`): calls `auth_service.logout_all_sessions`, emits `auth.logout_all.succeeded` (`INFO`, `user_id`, `ip_hash`), returns `MessageResponse(message="All sessions terminated successfully.")`.
  - `POST /change-password` (`operation_id="changePassword"`, `dependencies=[Depends(enforce_password_change_rate_limit)]`, `Depends(get_current_user)`): calls `auth_service.change_password`, on `403` emits `auth.password_change.failed` (`WARNING`, `reason="demo_account"` or `"invalid_credentials"`, `user_id`, `ip_hash`), on `200` calls `reset_failed_login_attempts(request, user.email)` and emits `auth.password_change.succeeded` (`INFO`, `user_id`, `ip_hash`), returns `TokenResponse`.
  - `POST /refresh`: when replay revokes sibling tokens (`family_revoked`), emits `auth.refresh.family_revoked` (`WARNING`, `user_id`, `ip_hash`) alongside `auth.refresh.failed` (`reason="token_revoked"`).

### 6. Contract Parity Refactoring
- Create `backend/tests/contract/test_session_security_openapi.py` asserting whole-API parity against `specs/008-session-security-and-password-management/contracts/openapi.yaml` (byte-identical to `specs/openapi.yaml`, 21 operations, 19 `ErrorCode` values, live conformance of `/auth/change-password` and `/auth/logout-all`).
- Narrow `backend/tests/contract/test_operational_hardening_openapi.py` so Feature 005 checks its 19-operation / 18-error-code historical subset against `specs/openapi.yaml` (matching the pattern used when Feature 005 superseded Feature 004).
- Narrow `backend/tests/contract/test_auth_openapi.py` so Feature 001 checks its 6 `/auth/*` operations as a subset of generated `/auth/*` operations (`set(documented) <= set(generated)`).
- Run `python -m scripts.sync_openapi_docs` to update `backend/app/openapi_docs.json`.

### 7. Frontend Account Security Panel (`US5`)
- `frontend/src/types/auth.ts`: add `"AUTH_DEMO_FORBIDDEN"` to `ErrorCode` union and export `ChangePasswordRequest`.
- `frontend/src/services/authApi.ts`: add `AUTH_DEMO_FORBIDDEN: true` to `KNOWN_ERROR_CODES`; add `changePassword(accessToken, body)` and `logoutAllSessions(accessToken)`.
- `frontend/src/services/describeError.ts`, `frontend/src/i18n/{messages,en,ptBR}.ts`: add `AUTH_DEMO_FORBIDDEN` copy and Account Security panel strings (EN + pt-BR).
- `frontend/src/context/AuthContext.tsx`:
  - End session immediately on `401 AUTH_TOKEN_REVOKED` (same branch as `AUTH_DEMO_SESSION_EXPIRED`).
  - Add `changePassword(payload)` (calls `authorizedRequest`, updates `session` via `replaceSession(toSession(tokens))`) and `signOutAll()` (calls `authorizedRequest(logoutAllSessions)` then `replaceSession(null)`).
- `frontend/src/components/AccountSecurityPanel.tsx` (or inside `SlideOver` opened from `WorkspacePage.tsx`):
  - Button in Workspace header for `!session.user.is_demo`: "Account security" / "Segurança da conta".
  - Form for changing password (`current_password`, `new_password`, `confirm_new_password`, validation reusing `frontend/src/validation/auth.ts`) + section for "Sign out of all devices" / "Sair de todos os dispositivos".

## Verification Strategy
- Backend: `pytest -v` (coverage `>= 93%`, including `test_migration_safety.py`, `test_migrations.py`, `test_session_security_openapi.py`, `test_openapi_docs.py`, and all unit/integration suites), `ruff check .`, `ruff format --check .`, `mypy app tests`.
- Frontend: `npm run lint`, `npx tsc --noEmit`, `npx vitest run`, `npm run build` (plus Playwright E2E if local stack available).
