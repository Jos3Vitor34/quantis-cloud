# Tasks: Feature 007 — Rate-Limit Network Normalization, Account Login Throttling & Security Audit Logging

**Input**: Design documents from `specs/007-auth-rate-limit-and-audit-logging/` (`spec.md`, `plan.md`, `monitoring.md`), `specs/domain.md` (§2.11), and `specs/openapi.yaml`.  
**Prerequisites**: Features `001`–`006` and PRs #1–#53 merged on `main`; GCP `quantis-web-runner` SA and `quantis-runtime-database-url` live in `quantis-cloud-jvf`.  
**Tests**: Strict Red-Green-Refactor TDD is **NON-NEGOTIABLE** (Constitution Principle III). Write failing tests first (Red), confirm expected failure, then implement minimal code (Green). Zero Alembic migrations, zero new API endpoints (19 operations), zero new `ErrorCode` values (18 codes).

---

## Phase 1: US1 — IPv6 `/64` Network Grouping for All Rate Limiters (P1)

- [x] T001 [US1] Write failing unit tests in `backend/tests/unit/test_auth_service.py` for `normalize_client_ip` and `hash_client_ip`:
  - IPv6 addresses in the same `/64` (compressed, expanded, uppercase hex, bracketed `[...]`, `%zone` scope ID) normalize to the same canonical `<prefix>/64` string and produce identical `hash_client_ip` digests.
  - IPv6 addresses in different `/64` prefixes produce distinct digests.
  - IPv4-mapped IPv6 addresses (`::ffff:198.51.100.1`, `::ffff:c633:6401`) unwrap to `"198.51.100.1"` and match native IPv4 `"198.51.100.1"` (never collapsing into `::ffff:0:0/64`).
  - Native IPv4 addresses preserve exact canonical hashing (`203.0.113.7`), and non-IP/blank fallbacks (`"unknown"`, `"testclient"`, `""`) return safely without raising.
- [x] T002 [US1] Implement `normalize_client_ip` using stdlib `ipaddress` in `backend/app/core/rate_limit.py` and invoke it inside `hash_client_ip`; verify T001 turns Green.
- [x] T003 [US1] Write integration tests in `backend/tests/integration/test_auth_endpoints.py` (with `ENV=staging` behind `X-Forwarded-For`) proving:
  - Rotating IPv6 addresses within one `/64` (`2001:db8:abcd:12::1` .. `::32`) exhausts the login budget after `LOGIN_RATE_LIMIT_PER_MINUTE` attempts (e.g., 10 x `401`, remaining `429 AUTH_RATE_LIMITED` with `Retry-After`), while an address in a different `/64` (`2001:db8:abcd:13::1`) has its own budget.
  - Rotating IPv6 addresses within one `/64` is also grouped on `/auth/demo`, `/auth/register`, and `/auth/refresh` (and IPv4-mapped `::ffff:198.51.100.1` shares the bucket of `198.51.100.1` without colliding with `::ffff:198.51.100.2`).

---

## Phase 2: US2 — Per-Account Failed-Login Throttling (P1)

- [x] T004 [US2] Write failing unit tests in `backend/tests/unit/test_config.py` for `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW` (default `10`, rejects `<= 0`) and `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS` (default `900`, rejects `<= 0`).
- [x] T005 [US2] Add `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW` and `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS` to `backend/app/core/config.py` and document them in `.env.example` to turn T004 Green.
- [x] T006 [US2] Write failing unit tests in `backend/tests/unit/test_auth_service.py` for:
  - `SlidingWindowRateLimiter.retry_after` (peek without recording), `record` (records up to `limit` without extending window once full; respects `max_keys` eviction and sliding window expiration), and `reset` (clears tracked key).
  - `hash_account_key` normalizes email (`strip().lower()`), uses salted SHA-256, never exposes the raw email, and is domain-separated from `hash_client_ip`.
- [x] T007 [US2] Implement `retry_after`, `record`, `reset`, `hash_account_key`, and login-account limiter helpers (`check_login_account_rate_limit`, `record_failed_login_attempt`, `reset_failed_login_attempts`) in `backend/app/core/rate_limit.py`, and instantiate `app.state.login_account_rate_limiter` in `backend/app/main.py` to turn T006 Green.
- [x] T008 [US2] Write failing integration tests in `backend/tests/integration/test_auth_endpoints.py` verifying:
  - `N` failed login attempts targeting the same email (with mixed case/padding) from `N` distinct IPv4 / distinct IPv6 `/64` networks receive `401`, and attempt `N + 1` from a brand-new IP receives `429 AUTH_RATE_LIMITED` with `Retry-After` and executes **zero** DB queries and **zero** Argon2id verifications.
  - Repeated rejected attempts while throttled do not extend `Retry-After`.
  - A successful login (`200 OK`) before exhaustion resets the account bucket, and repeated valid logins never trigger account throttling.
  - Unknown emails and `@demo.quantis.local` emails throttle identically to registered accounts (zero enumeration).
  - Malformed `422` login payloads do not record hits against the account bucket.
- [x] T009 [US2] Wire `check_login_account_rate_limit`, `record_failed_login_attempt`, and `reset_failed_login_attempts` into `POST /api/v1/auth/login` in `backend/app/api/v1/endpoints/auth.py` to turn T008 Green.

---

## Phase 3: US3 — Structured Zero-PII Security Audit Logging & SQL Parameter Redaction (P1)

- [x] T010 [US3] Write failing unit tests in `backend/tests/unit/test_audit_log.py` covering:
  - `emit_security_event` emits a single-line compact JSON string on logger `app.security` containing `severity`, `logger="app.security"`, `event`, and truncated 16-hex-char `ip_hash` (and 16-hex-char `account_hash` when provided), omitting `None` fields.
  - `_configure_app_logging()` configures `app.security` idempotently with `propagate = False` and raw `%(message)s` formatting (no text prefix before JSON).
  - `get_engine()` in `backend/app/core/database.py` sets `hide_parameters=True`, verified by checking `engine.sync_engine.hide_parameters is True` and confirming a `StatementError` string omits bound parameter values.
- [x] T011 [US3] Create `backend/app/core/audit_log.py`, configure `app.security` in `backend/app/main.py` (`_configure_app_logging`), and add `hide_parameters=True` to `create_async_engine` in `backend/app/core/database.py` to turn T010 Green.
- [x] T012 [US3] Write failing integration tests in `backend/tests/integration/test_auth_endpoints.py` (capturing `app.security` records) verifying structured JSON emission and **zero PII** (asserting raw email, raw IP, password, access token, and refresh token never appear in any captured log message) for:
  - `auth.register.succeeded` (`INFO`, `user_id`) and `auth.register.failed` (`WARNING`, `reason="email_already_exists"`, `account_hash`).
  - `auth.login.succeeded` (`INFO`, `user_id`) and `auth.login.failed` (`WARNING`, `reason="invalid_credentials"`, `account_hash`).
  - `auth.demo.succeeded` (`INFO`, `user_id`).
  - `auth.refresh.succeeded` (`INFO`, `user_id`) and `auth.refresh.failed` (`WARNING`, covering `token_invalid`, `token_revoked` with `user_id`, `token_expired` with `user_id`, and `demo_session_expired` with `user_id`).
  - `auth.logout.succeeded` (`INFO`, `user_id`) and `auth.logout.failed` (`WARNING`, `reason="token_invalid"`).
  - `rate_limit.rejected` (`WARNING`) for both `scope="ip"` (including `limiter`, `error_code`, `retry_after`) and `scope="account"` (`limiter="login_account"`, `account_hash`, `error_code`, `retry_after`).
- [x] T013 [US3] Wire `emit_security_event` into `backend/app/core/rate_limit.py`, `backend/app/api/v1/endpoints/auth.py`, and `backend/app/services/auth_service.py` (returning `user_id` on `logout_session` and carrying internal `log_user_id` context on auth `AppError` without changing HTTP response payloads) to turn T012 Green.

---

## Phase 4: US4 — CD Pinning, OpenAPI Prose Sync & Full Verification (P2)

- [x] T014 [US4] Add a failing test in `backend/tests/unit/test_cicd_workflows.py` asserting that `.github/workflows/cd.yml` sets `WEB_RUNTIME_SERVICE_ACCOUNT` to `quantis-web-runner@${{ vars.GCP_PROJECT_ID }}.iam.gserviceaccount.com` and passes `--service-account="$WEB_RUNTIME_SERVICE_ACCOUNT"` to `gcloud run deploy quantis-web`; then update `.github/workflows/cd.yml` to turn it Green.
- [x] T015 [US4] From `backend/`, run `python -m scripts.sync_openapi_docs` to sync `backend/app/openapi_docs.json` with the updated `specs/openapi.yaml` prose and confirm `tests/contract/test_openapi_docs.py`, `tests/contract/test_auth_openapi.py`, and `tests/contract/test_operational_hardening_openapi.py` all pass.
- [ ] T016 Run all backend verification gates from `backend/`: `pytest -v` (coverage `>= 93%`), `ruff check .`, `ruff format --check .`, and `mypy app tests`. Update `CLAUDE.md` as needed, then report to the user for `agy` sign-off and GCP Cloud Monitoring policy application (`specs/007-auth-rate-limit-and-audit-logging/monitoring.md`).
