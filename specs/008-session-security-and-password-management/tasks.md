# Tasks: Feature 008 — Session Security, Global Revocation & Password Management

**Input**: Design documents from `specs/008-session-security-and-password-management/` (`spec.md`, `plan.md`, `data-model.md`, `contracts/openapi.yaml`), `specs/domain.md`, and `specs/openapi.yaml`.  
**Prerequisites**: Features `001`–`007` merged on `main` and live in production.  
**Tests**: Strict Red-Green-Refactor TDD is **NON-NEGOTIABLE** (Constitution Principle III). Write failing tests first (Red), confirm expected failure, then implement minimal code (Green).

---

## Phase 1: Schema, Migration & Settings (`US1`–`US4`)

- [x] T001 [US1] Write failing unit tests in `backend/tests/unit/test_config.py` for `MAX_SESSION_LIFETIME_DAYS` (default `30`, rejects `<= 0`, rejects `< REFRESH_TOKEN_EXPIRE_DAYS`) and `PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR` (default `5`, rejects `<= 0`).
- [x] T002 [US1] Add `MAX_SESSION_LIFETIME_DAYS`, `PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR`, and the lifetime cross-field validator to `backend/app/core/config.py`, and document both in `.env.example` to turn T001 Green.
- [ ] T003 [US1/US2/US3] Author expand-only Alembic migration `backend/alembic/versions/0006_session_security.py` (down_revision `0005_vertex_daily_usage`) adding `users.token_version` (`INTEGER NOT NULL DEFAULT 0` + non-negative check constraint), `refresh_tokens.family_id` (`UUID`, nullable, indexed), and `refresh_tokens.session_expires_at` (`TIMESTAMPTZ`, nullable); update `backend/app/models/user.py` and `backend/app/models/refresh_token.py`. Verify `tests/unit/test_migration_safety.py` and `tests/integration/test_migrations.py` pass (extending `test_migrations.py` to cover `0006_session_security` upgrade/downgrade).

---

## Phase 2: JWT `ver` Claim, Absolute Session Lifetime & Family Replay Revocation (`US1`–`US3`)

- [ ] T004 [US3] Write failing unit tests in `backend/tests/unit/test_security.py` (or `test_auth_service.py`) verifying:
  - `create_access_token(..., token_version=3)` embeds `"ver": 3` and `decode_access_token` returns `claims.ver == 3`.
  - A legacy token omitting `"ver"` decodes cleanly with `claims.ver == 0` (rolling-deploy compatibility).
  - Non-integer, boolean (`True`), or negative `"ver"` claims raise `TokenInvalidError`.
- [ ] T005 [US3] Update `AccessTokenClaims`, `create_access_token`, and `decode_access_token` in `backend/app/core/security.py`, and add the `claims.ver != user.token_version -> 401 AUTH_TOKEN_REVOKED` check in `backend/app/api/deps.py` to turn T004 Green.
- [ ] T006 [US1/US2] Write failing unit & integration tests in `backend/tests/unit/test_auth_service.py` and `backend/tests/integration/test_auth_endpoints.py` verifying:
  - Initial standard login sets `family_id` (UUID) and `session_expires_at = created_at + MAX_SESSION_LIFETIME_DAYS`; rotations inherit the exact same `family_id` and immutable `session_expires_at`.
  - Rotating past `session_expires_at` (including for legacy rows where `session_expires_at IS NULL`, falling back to `created_at + MAX_SESSION_LIFETIME_DAYS`) returns `401 AUTH_TOKEN_EXPIRED` without issuing new tokens.
  - Rotating near `session_expires_at` clamps both `RefreshToken.expires_at` and `TokenResponse.expires_in` to the remaining time.
  - Replaying a previously rotated/revoked refresh token immediately revokes all still-active tokens sharing its `family_id`, commits that revocation, emits `auth.refresh.family_revoked` and `auth.refresh.failed` (`reason="token_revoked"`), and leaves unrelated login families of the same user active.
- [ ] T007 [US1/US2] Update `new_demo_refresh_token`, `new_refresh_token`, `issue_token_pair`, and `refresh_session` in `backend/app/services/auth_service.py` (and `refresh_session` audit logging in `backend/app/api/v1/endpoints/auth.py`) to turn T006 Green.

---

## Phase 3: `POST /api/v1/auth/logout-all` & `POST /api/v1/auth/change-password` (`US3`, `US4`)

- [ ] T008 [US3] Write failing integration tests in `backend/tests/integration/test_auth_endpoints.py` for `POST /api/v1/auth/logout-all`:
  - Requires `BearerAuth` (`401` when missing/invalid/expired/revoked).
  - Increments `users.token_version` and revokes every unrevoked refresh token for the caller across multiple devices/families.
  - Immediately invalidates all previously issued access JWTs (`401 AUTH_TOKEN_REVOKED` on `/auth/me`, even within the same second!) and refresh tokens (`401 AUTH_TOKEN_REVOKED` on `/auth/refresh`), while leaving other users' sessions untouched.
  - Logging in immediately afterwards issues a valid token with the incremented `ver`.
  - Emits `auth.logout_all.succeeded` (`INFO`, `user_id`, `ip_hash`, zero PII) and is not rate-limited.
- [ ] T009 [US3] Implement `logout_all_sessions` in `backend/app/services/auth_service.py` and `POST /logout-all` (`operation_id="logoutAllSessions"`) in `backend/app/api/v1/endpoints/auth.py` to turn T008 Green.
- [ ] T010 [US4] Write failing unit & integration tests in `backend/tests/unit/test_auth_service.py` and `backend/tests/integration/test_auth_endpoints.py` for `POST /api/v1/auth/change-password`:
  - Schema validation (`ChangePasswordRequest` rejects extra fields, empty `current_password`, weak `new_password` with friendly non-regex message `"Must contain at least one letter and one number."`).
  - Demo user receives `403 AUTH_DEMO_FORBIDDEN` and emits `auth.password_change.failed` (`reason="demo_account"`).
  - Wrong `current_password` receives `403 AUTH_INVALID_CREDENTIALS` (not `401`) and emits `auth.password_change.failed` (`reason="invalid_credentials"`).
  - Same `new_password == current_password` receives `422 VALIDATION_ERROR` after verifying `current_password`.
  - Valid change updates `hashed_password`, increments `token_version`, revokes all prior refresh tokens, returns fresh `TokenResponse` (working on `/auth/me` and `/auth/refresh`), invalidates prior devices' access JWTs and refresh tokens (`401 AUTH_TOKEN_REVOKED`), resets the account's failed-login rate-limit bucket, makes old password fail `/auth/login` and new password succeed, and emits `auth.password_change.succeeded` (`INFO`, zero PII).
  - Enforces `PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR` per IPv4 / IPv6 `/64` network (`429 AUTH_RATE_LIMITED` + `Retry-After` + `rate_limit.rejected` with `limiter="password_change"`).
  - Respects `_run_password_op` concurrency cap (`429` when password slots are saturated).
- [ ] T011 [US4] Add `ErrorCode.AUTH_DEMO_FORBIDDEN` (`backend/app/core/exceptions.py`), `ChangePasswordRequest` (`backend/app/schemas/auth.py`), `enforce_password_change_rate_limit` (`backend/app/core/rate_limit.py`), `app.state.password_change_rate_limiter` + `"new_password"` in `PATTERN_MISMATCH_MESSAGES` (`backend/app/main.py`), `change_password` (`backend/app/services/auth_service.py`), and `POST /change-password` (`backend/app/api/v1/endpoints/auth.py`) to turn T010 Green.

---

## Phase 4: OpenAPI Contract Parity & Documentation Sync (`US3`, `US4`)

- [ ] T012 [US3/US4] Create `backend/tests/contract/test_session_security_openapi.py` verifying:
  - `specs/008-session-security-and-password-management/contracts/openapi.yaml` is byte-identical to `specs/openapi.yaml`.
  - Canonical spec and generated `/openapi.json` declare exactly 21 operations and 19 `ErrorCode` values in order, structurally matching every operation, schema, and security scheme.
  - Live conformance of `POST /api/v1/auth/logout-all` (`200`, `401`) and `POST /api/v1/auth/change-password` (`200`, `401`, `403`, `422`, `429`).
- [ ] T013 [US3/US4] Narrow `backend/tests/contract/test_operational_hardening_openapi.py` (to Feature 005's 19-operation / 18-error-code subset against `specs/openapi.yaml`) and `backend/tests/contract/test_auth_openapi.py` (to Feature 001's 6 `/auth/*` operations as a subset of generated `/auth/*`), then run `python -m scripts.sync_openapi_docs` from `backend/` so `backend/app/openapi_docs.json` and `tests/contract/test_openapi_docs.py` pass.

---

## Phase 5: Frontend Account Security Panel (`US5`)

- [ ] T014 [US5] Update `frontend/src/types/auth.ts`, `frontend/src/services/authApi.ts`, `frontend/src/services/describeError.ts`, `frontend/src/i18n/{messages,en,ptBR}.ts`, and `frontend/src/context/AuthContext.tsx` to add `AUTH_DEMO_FORBIDDEN`, `ChangePasswordRequest`, `changePassword`, `logoutAllSessions`, immediate session clear on `401 AUTH_TOKEN_REVOKED`, and `signOutAll()`. Add Vitest tests covering `authApi`, `describeError`, and `AuthContext`.
- [ ] T015 [US5] Implement the bilingual Account Security panel (`SlideOver` triggered from `WorkspacePage` for standard users only, hidden for demo users) with Change Password (validation + confirmation + feedback) and Sign Out of All Devices controls, with Vitest component tests in both EN and pt-BR.

---

## Phase 6: Verification & Handoff

- [ ] T016 Run all backend verification gates from `backend/` (`pytest -v` with coverage `>= 93%`, `ruff check .`, `ruff format --check .`, `mypy app tests`) and frontend gates from `frontend/` (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`, `npm run build`). Update `CLAUDE.md` as needed and report to the user for `agy` sign-off.
