# Feature Specification: Rate-Limit Network Normalization, Account Login Throttling & Security Audit Logging

**Feature Branch**: `feat/007-auth-rate-limit-and-audit-logging`  
**Created**: 2026-12-23  
**Status**: Ready for Execution (`agy` — 2026-12-23)  
**API / Schema Impact**: Zero new endpoints (19 operations unchanged), zero new `ErrorCode` values (18 codes unchanged), zero Alembic migrations. `specs/domain.md` (§2.11) and `specs/openapi.yaml` (`/api/v1/auth/login` prose & `429` description, synced to `001` and `005` contract copies) updated; builder MUST run `python -m scripts.sync_openapi_docs`.

## Overview

Close the two highest-priority findings from the 2026-12-23 security audit (plus two tightly coupled operational hardening follow-ups from the GCP IAM & logging review):

1. **IPv6 `/64` Network Grouping Across All Rate Limiters (US1)**: Stop IPv6 interface-ID rotation from bypassing all eight IP-scoped rate limiters (`demo`, `register`, `login`, `refresh`, `audit_upload`, `executive_report`, `audit_export`, `batch_evaluation`), while unwrapping IPv4-mapped IPv6 addresses so they never collide.
2. **Per-Account Failed-Login Throttling (US2)**: Defend individual accounts against distributed password-spraying attacks on `POST /api/v1/auth/login` using an in-memory sliding window keyed by salted normalized-email hash (zero Redis, zero DB writes on failed logins, zero email enumeration, zero permanent lockout DoS).
3. **Structured Zero-PII Security Audit Logging & SQL Parameter Redaction (US3)**: Emit single-line Cloud Logging `jsonPayload` events on a dedicated `app.security` logger for authentication lifecycle and rate-limit rejections, and enable SQLAlchemy `hide_parameters=True` so private DB error logs never leak bound emails or financial values.
4. **CD `quantis-web` Service Account Pinning & Cloud Monitoring Alerting Runbook (US4)**: Pin the newly provisioned zero-privilege `quantis-web-runner` service account in `.github/workflows/cd.yml` (verified by `test_cicd_workflows.py`) and document the GCP Free Tier log-based metrics and alerting policies (`monitoring.md`).

---

## User Stories & Acceptance Criteria

### US1 — IPv6 `/64` Network Grouping for All Rate Limiters (Priority: P1)
As a platform operator protecting authentication endpoints and cost-bearing Vertex AI / GCS routes on Cloud Run, I want all IPv6 client addresses within the same `/64` allocation to share a single rate-limit bucket so an attacker rotating interface IDs on one residential or cloud connection cannot bypass rate limits.

- **AC-1.1 (IPv6 `/64` normalization)**: Any two IPv6 addresses sharing the same `/64` network prefix (regardless of compression, uppercase/lowercase hex, optional `[...]` brackets, or `%zone` scope IDs, e.g., `2001:db8:abcd:12::1`, `2001:0db8:abcd:0012:ffff:ffff:ffff:ffff`, `2001:DB8:ABCD:12::dead:beef`) MUST normalize to the exact same canonical bucket (`2001:db8:abcd:12::/64`) and share one budget across all 8 IP-scoped rate limiters.
- **AC-1.2 (Distinct `/64` isolation)**: IPv6 addresses in different `/64` prefixes (e.g., `2001:db8:abcd:12::1` vs. `2001:db8:abcd:13::1`) MUST normalize to distinct buckets and keep independent budgets.
- **AC-1.3 (IPv4-mapped IPv6 unwrapping)**: IPv4-mapped IPv6 addresses (`::ffff:198.51.100.1`, `::ffff:c633:6401`) MUST unwrap to their canonical IPv4 string (`198.51.100.1`) so they match native IPv4 requests from the same host and NEVER collapse into a shared `::ffff:0:0/64` bucket.
- **AC-1.4 (IPv4 and fallback preservation)**: Standard IPv4 addresses MUST preserve canonical `str(addr)` behavior (preserving existing `hash_client_ip("203.0.113.7", secret=...)` digest behavior), and unparseable/non-IP strings (`"unknown"`, `"testclient"`) or empty strings MUST fall back safely without raising `ValueError`.
- **AC-1.5 (All 8 limiters covered)**: Because normalization occurs inside `hash_client_ip` (or `_client_key`), rotating IPv6 interface IDs within one `/64` MUST be blocked uniformly on `/auth/login`, `/auth/register`, `/auth/demo`, `/auth/refresh`, `/audits`, `/audits/{id}/executive-report`, `/audits/{id}/export`, and `/batches`.

### US2 — Per-Account Failed-Login Throttling (Priority: P1)
As a standard user of Quantis Cloud, I want repeated failed password attempts against my email address from multiple IP networks to be rate-limited automatically without exposing whether my email is registered or permanently locking my account.

- **AC-2.1 (Configurable bounded sliding window)**: Add `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW: int = Field(default=10, gt=0)` and `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=900, gt=0)` to `Settings` and `.env.example`. The per-account limiter MUST use `SlidingWindowRateLimiter` in app state (`app.state.login_account_rate_limiter`, bounded to `DEFAULT_MAX_KEYS = 10_000`, zero Redis, Constitution VI).
- **AC-2.2 (Domain-separated salted key, no raw emails in memory)**: The account bucket key MUST be a salted SHA-256 hex digest of the normalized email (`strip().lower()`) with an explicit domain separator (`f"account:{normalized_email}:{secret}"`), so plaintext emails are never stored in memory and account keys cannot collide with IP keys.
- **AC-2.3 (Check before DB/Argon2id work)**: On `POST /api/v1/auth/login`, after the IP rate limit and request body validation pass, the handler MUST peek at the account limiter (`retry_after`) **before** querying PostgreSQL or acquiring an Argon2id slot. If the account bucket is exhausted, it MUST immediately return `429 Too Many Requests` with `ErrorCode.AUTH_RATE_LIMITED`, the same generic detail `"Too many sign-in attempts. Try again later."`, and a `Retry-After` header (`>= 1` whole second), executing **zero** DB queries and **zero** password verifications, and MUST NOT extend the lockout window.
- **AC-2.4 (Increment only on failure; reset on success)**:
  - Each failed login (`AUTH_INVALID_CREDENTIALS`) MUST record one failure hit against the account key (capped at `limit` so concurrent overflow never grows the deque or extends the window). After `N` failed attempts from `N` distinct IPs/networks, attempt `N + 1` from any IP MUST receive `429 AUTH_RATE_LIMITED` + `Retry-After`.
  - A successful login (`200 OK`) MUST clear (`reset`) the account's failure history so legitimate users who mistype their password and then succeed start clean, and repeated valid logins never throttle the account.
  - Malformed requests (`422`) MUST NOT touch the account limiter.
- **AC-2.5 (Anti-enumeration parity)**: Failed attempts against unrecognized emails and `@demo.quantis.local` emails MUST record hits and enforce `429` identically to registered standard accounts, revealing nothing about account existence.
- **AC-2.6 (Case & whitespace normalization)**: `"  Analyst@Quantis.IO "` and `"analyst@quantis.io"` MUST share the exact same per-account bucket.
- **Accepted trade-off (Targeted lockout)**: Without CAPTCHA, trusted-device cookies, or email unlock, an attacker who knows a user's email can keep the 15-minute window full by retrying as slots reopen. This is accepted over distributed password-spraying immunity and bounded by the short sliding window, `/64` IP throttling, and Cloud Monitoring alerting.

### US3 — Structured Zero-PII Security Audit Logging & SQL Parameter Redaction (Priority: P1)
As a security operator monitoring `quantis-api` in Google Cloud Logging, I want every authentication lifecycle outcome and rate-limit rejection logged as structured JSON without leaking PII or credentials, and I want database exceptions to omit bound SQL parameters.

- **AC-3.1 (Cloud Logging `jsonPayload` compatibility)**: Configure a dedicated `app.security` logger in `_configure_app_logging()` with `propagate = False` and a raw `%(message)s` formatter writing single-line compact JSON (`json.dumps(..., separators=(",", ":"), sort_keys=True)`) to stderr so Google Cloud Logging ingests every event as structured `jsonPayload` with `"severity"` (`"INFO"` or `"WARNING"`) mapped automatically.
- **AC-3.2 (Required event catalog)**: Emit structured events for all authentication and rate-limit outcomes:
  - `auth.register.succeeded` (`INFO`): `user_id`, `ip_hash`
  - `auth.register.failed` (`WARNING`): `reason="email_already_exists"`, `account_hash`, `ip_hash`
  - `auth.login.succeeded` (`INFO`): `user_id`, `ip_hash`
  - `auth.login.failed` (`WARNING`): `reason="invalid_credentials"`, `account_hash`, `ip_hash`
  - `auth.demo.succeeded` (`INFO`): `user_id`, `ip_hash`
  - `auth.refresh.succeeded` (`INFO`): `user_id`, `ip_hash`
  - `auth.refresh.failed` (`WARNING`): `reason` in `{"token_invalid", "token_revoked", "token_expired", "demo_session_expired"}`, `ip_hash`, and `user_id` only when the token resolved to a known user
  - `auth.logout.succeeded` (`INFO`): `user_id`, `ip_hash`
  - `auth.logout.failed` (`WARNING`): `reason="token_invalid"`, `ip_hash`
  - `rate_limit.rejected` (`WARNING`): `scope` (`"ip"` or `"account"`), `limiter` (e.g., `"login"`, `"login_account"`, `"register"`, `"demo"`, `"refresh"`, `"audit_upload"`, `"executive_report"`, `"audit_export"`, `"batch_evaluation"`), `error_code`, `retry_after`, `ip_hash`, plus `account_hash` when `scope == "account"`
- **AC-3.3 (Zero-PII & correlation-safe hashes)**:
  - Security audit logs MUST NEVER contain plaintext email addresses, raw IP addresses, passwords, JWTs, or refresh tokens.
  - `ip_hash` and `account_hash` MUST be the first **16 hex characters** of the salted SHA-256 digest (`hash_client_ip(...)[:16]`, `hash_account_key(...)[:16]`).
- **AC-3.4 (SQLAlchemy `hide_parameters=True`)**: `create_async_engine` in `backend/app/core/database.py` MUST pass `hide_parameters=True` so SQLAlchemy replaces bound SQL parameters with `[SQL parameters hidden due to hide_parameters=True]` in `StatementError` exceptions and SQL logs (noting that PostgreSQL server-generated `DETAIL:` lines on unhandled constraint violations remain outside SQLAlchemy's parameter formatter).

### US4 — CD `quantis-web` Service Account Pinning & Alerting Specification (Priority: P2)
As a platform operator maintaining least-privilege GCP deployments, I want `.github/workflows/cd.yml` to pin the dedicated zero-privilege `quantis-web-runner` service account on every `quantis-web` deployment and to have a concrete, Free-Tier Cloud Monitoring alerting specification ready to apply after deploy.

- **AC-4.1 (CD workflow pinning)**: `.github/workflows/cd.yml` MUST define `WEB_RUNTIME_SERVICE_ACCOUNT: quantis-web-runner@${{ vars.GCP_PROJECT_ID }}.iam.gserviceaccount.com` and pass `--service-account="$WEB_RUNTIME_SERVICE_ACCOUNT"` to `gcloud run deploy quantis-web`, pinned by a unit test in `backend/tests/unit/test_cicd_workflows.py`.
- **AC-4.2 (Monitoring runbook)**: `specs/007-auth-rate-limit-and-audit-logging/monitoring.md` documents the exact Cloud Logging log-based metrics and Cloud Monitoring alert policies (Free Tier) targeting `jsonPayload.logger="app.security"` events and Cloud Run 5xx responses.

---

## Functional Requirements
- **FR-001**: Implement `normalize_client_ip(ip: str) -> str` in `backend/app/core/rate_limit.py` using Python stdlib `ipaddress` (IPv4 canonical, IPv4-mapped IPv6 unwrapped to IPv4, IPv6 masked to `/64` after stripping brackets/zone IDs, unparseable/blank fallback) and apply it inside `hash_client_ip`.
- **FR-002**: Extend `SlidingWindowRateLimiter` with atomic non-awaiting `retry_after(key: str) -> int | None`, `record(key: str) -> None`, and `reset(key: str) -> None` methods while preserving existing `hit(key)` and `refund(key)` behavior.
- **FR-003**: Add `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW` (default `10`, `> 0`) and `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS` (default `900`, `> 0`) to `Settings` and `.env.example`, instantiate `app.state.login_account_rate_limiter` in `create_app()`, and wire `hash_account_key` + peek/record/reset into `POST /api/v1/auth/login`.
- **FR-004**: Create `backend/app/core/audit_log.py` exposing structured JSON security audit helpers on `logging.getLogger("app.security")`, configure `app.security` with raw JSON formatting (`propagate = False`) in `_configure_app_logging()`, and emit events from `rate_limit.py` and `auth.py` / `auth_service.py`.
- **FR-005**: Enable `hide_parameters=True` in `backend/app/core/database.py` (`get_engine`).
- **FR-006**: Pin `--service-account="$WEB_RUNTIME_SERVICE_ACCOUNT"` on `quantis-web` in `.github/workflows/cd.yml` and cover it in `backend/tests/unit/test_cicd_workflows.py`.
- **FR-007**: Sync `backend/app/openapi_docs.json` via `python -m scripts.sync_openapi_docs` after updating `specs/openapi.yaml` so `test_openapi_docs.py` and all contract parity tests pass.

## Success Criteria
- **SC-001**: 50 failed login attempts from 50 distinct IPv6 addresses in the same `/64` prefix are stopped at the per-network limit (first 10 get `401`, remaining 40 get `429 AUTH_RATE_LIMITED` with `Retry-After`), and rotating IPv6 interface IDs in one `/64` is equally blocked on the other 7 IP-limited endpoints.
- **SC-002**: 10 failed login attempts against one normalized email across 10 distinct IPv4 addresses or distinct IPv6 `/64` prefixes cause attempt 11 from an 11th network to receive `429 AUTH_RATE_LIMITED` with `Retry-After` without touching PostgreSQL or Argon2id; a successful login before exhaustion resets the account bucket; unknown and demo emails behave identically to registered accounts.
- **SC-003**: Every auth lifecycle outcome and rate-limit rejection emits a valid single-line JSON record on `app.security` with `severity`, `logger`, `event`, and truncated 16-hex hashes, containing zero plaintext emails, raw IPs, passwords, or tokens.
- **SC-004**: SQLAlchemy `StatementError` exceptions raised through `get_engine()` do not include bound SQL parameter values.
- **SC-005**: All verification gates pass: `pytest -v` (coverage `>= 93%`, including all OpenAPI contract tests), `ruff check .`, `ruff format --check .`, `mypy app tests`, and `.github/workflows/cd.yml` pins `quantis-web-runner`.
