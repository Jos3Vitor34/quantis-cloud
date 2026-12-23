# Implementation Plan: Feature 007 — Rate-Limit Network Normalization, Account Login Throttling & Security Audit Logging

**Branch**: `feat/007-auth-rate-limit-and-audit-logging` | **Date**: 2026-12-23 | **Spec**: `specs/007-auth-rate-limit-and-audit-logging/spec.md`

## Summary

A zero-migration, zero-new-dependency backend and CD security-hardening feature closing the two highest-priority items from the 2026-12-23 security audit plus two operational hardening items:
1. **IPv6 `/64` network normalization** (`backend/app/core/rate_limit.py`) across all 8 IP-scoped rate limiters.
2. **Per-account failed-login sliding-window rate limit** (`backend/app/core/config.py`, `backend/app/core/rate_limit.py`, `backend/app/main.py`, `backend/app/api/v1/endpoints/auth.py`, `.env.example`).
3. **Structured zero-PII JSON security audit logging & SQL parameter redaction** (`backend/app/core/audit_log.py`, `backend/app/main.py`, `backend/app/core/rate_limit.py`, `backend/app/api/v1/endpoints/auth.py`, `backend/app/services/auth_service.py`, `backend/app/core/database.py`).
4. **CD `quantis-web` service account pinning & OpenAPI prose sync** (`.github/workflows/cd.yml`, `backend/app/openapi_docs.json`).

## Constitution Check

| Principle | Status | Notes |
| :--- | :--- | :--- |
| I. Strict English & Code Quality | PASS | 100% English across specs, code, logs, tests, and workflows; `ruff`, `mypy --strict`, `pytest --cov=app` (`>= 93%`). |
| II. Contract-First SDD | PASS | `specs/domain.md` §2.11 and `specs/openapi.yaml` updated first (19 operations, 18 `ErrorCode` values unchanged); `app/openapi_docs.json` synced via `scripts.sync_openapi_docs`. |
| III. Red-Green-Refactor TDD | PASS | Every user story starts with failing unit/integration tests before minimal implementation. |
| IV. Role Separation | PASS | `agy` owns `specs/`; `claude` implements `backend/` and `.github/workflows/`. |
| V. Security by Design | PASS | Eliminates IPv6 `/64` bypass, mitigates distributed credential stuffing without email enumeration or permanent lockout DoS, logs structured security events with zero PII, redacts SQL bind parameters. |
| VI. GCP FinOps (< $10/mo) | PASS | Zero Redis/Memorystore, zero DB writes on failed logins, zero new paid GCP resources; Cloud Logging structured logs and Monitoring policies fit within the GCP Free Tier. |

## Technical Design

### 1. IPv6 `/64` Network Normalization (`US1`)
File: `backend/app/core/rate_limit.py`

Add `normalize_client_ip(ip: str) -> str` using stdlib `ipaddress`:
```python
def normalize_client_ip(ip: str) -> str:
    """Group IPv6 addresses by /64 prefix; unwrap IPv4-mapped IPv6; preserve IPv4 & fallbacks."""
    cleaned = ip.strip()
    if not cleaned:
        return UNKNOWN_CLIENT
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1].strip()
    if "%" in cleaned:
        # Strip IPv6 zone ID (e.g. fe80::1%eth0) before network masking.
        cleaned = cleaned.split("%", 1)[0]
    try:
        address = ipaddress.ip_address(cleaned)
    except ValueError:
        return cleaned
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        # Construct unzoned IPv6Network at /64 so every interface ID in the subnet shares one key.
        return str(ipaddress.IPv6Network((address, 64), strict=False))
    return str(address)
```

Update `hash_client_ip(ip: str, *, secret: str) -> str`:
```python
def hash_client_ip(ip: str, *, secret: str) -> str:
    """Salted SHA-256 digest of the normalized client network (IPv4 or IPv6 /64)."""
    normalized = normalize_client_ip(ip)
    return hashlib.sha256(f"{normalized}:{secret}".encode()).hexdigest()
```
- **Why normalize inside `hash_client_ip`?**
  - `resolve_client_ip(request)` stays unchanged (preserving existing unit tests that assert the raw resolved hop).
  - Every IP-scoped limiter (`demo`, `register`, `login`, `refresh`, `audit_upload`, `executive_report`, `audit_export`, `batch_evaluation`) goes through `_client_key(request) -> hash_client_ip(...)`, so all 8 limiters gain IPv6 `/64` grouping automatically.
  - Security audit logs calling `hash_client_ip(...)[:16]` correlate the exact same normalized network key as the rate limiters without ever retaining raw interface IDs.

### 2. Per-Account Failed-Login Throttling (`US2`)
Files: `backend/app/core/config.py`, `.env.example`, `backend/app/core/rate_limit.py`, `backend/app/main.py`, `backend/app/api/v1/endpoints/auth.py`

1. **Settings (`backend/app/core/config.py` & `.env.example`)**:
   - `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW: int = Field(default=10, gt=0)`
   - `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=900, gt=0)`
2. **Limiter methods (`SlidingWindowRateLimiter` in `rate_limit.py`)**:
   - `retry_after(self, key: str) -> int | None`:
     - Read-only peek (never appends a hit). Reads `now = self._clock()`, expires old timestamps for `key` if tracked, drops `key` if empty, and returns `math.ceil((hits[0] - now) + self._window)` if `len(hits) >= self._limit`, else `None`.
   - `record(self, key: str) -> None`:
     - Runs `self._sweep(now)`, evicts oldest key if `key not in self._hits and len(self._hits) >= self._max_keys`, expires old timestamps, and appends `now` **only if `len(hits) < self._limit`** (so concurrent bursts at the boundary cannot grow the deque beyond `limit` or extend the lockout window).
   - `reset(self, key: str) -> None`:
     - `self._hits.pop(key, None)` — clears failure history on successful login.
3. **Domain-separated account key helper (`rate_limit.py`)**:
   ```python
   def hash_account_key(email: str, *, secret: str) -> str:
       """Salted SHA-256 digest of a normalized email, domain-separated from IP hashes."""
       normalized = email.strip().lower()
       return hashlib.sha256(f"account:{normalized}:{secret}".encode()).hexdigest()
   ```
4. **App state wiring (`backend/app/main.py`)**:
   ```python
   app.state.login_account_rate_limiter = SlidingWindowRateLimiter(
       limit=settings.LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW,
       window_seconds=settings.LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS,
   )
   ```
5. **Login endpoint lifecycle (`backend/app/api/v1/endpoints/auth.py`)**:
   - Guard order on `POST /api/v1/auth/login`:
     1. `RequestBodyGuard` (16 KB cap)
     2. `enforce_login_rate_limit` (route dependency — per-network `/64` limit, runs before body validation & DB session)
     3. Pydantic `UserLoginRequest` validation (normalizes `payload.email`)
     4. `check_login_account_rate_limit(request, payload.email)` — peeks `retry_after(account_key)` **before** any DB query or Argon2id work. If exhausted: logs `rate_limit.rejected` (`scope="account"`, `limiter="login_account"`) and raises `AppError(ErrorCode.AUTH_RATE_LIMITED, "Too many sign-in attempts. Try again later.", status_code=429, headers={"Retry-After": str(retry_after)})`.
     5. Execute `await auth_service.authenticate_user(session, payload)`:
        - On `AppError` with `error_code == ErrorCode.AUTH_INVALID_CREDENTIALS`: call `record_failed_login_attempt(request, payload.email)` and emit `auth.login.failed`, then re-raise.
        - On `200 OK` success: call `reset_failed_login_attempts(request, payload.email)` and emit `auth.login.succeeded`, then return `TokenResponse`.
   - Note on DB connection safety: `get_db_session` creates a lazy `AsyncSession` (no TCP connection is checked out from the pool until a statement executes), so raising `429` in step 4 executes zero SQL queries and opens zero DB connections. Even better, `check_login_account_rate_limit` may be placed in a FastAPI dependency or at the top of `login_user` before `authenticate_user` (verify via test with a stubbed/counted `session` or engine checkout that zero queries execute on account-throttled login!).

### 3. Structured Zero-PII Security Audit Logging & SQL Parameter Redaction (`US3`)
Files: `backend/app/core/audit_log.py`, `backend/app/main.py`, `backend/app/core/rate_limit.py`, `backend/app/api/v1/endpoints/auth.py`, `backend/app/services/auth_service.py`, `backend/app/core/database.py`

1. **Logger setup (`backend/app/main.py`)**:
   - In `_configure_app_logging()`: configure `logging.getLogger("app.security")` at `logging.INFO`, set `propagate = False`, and attach one idempotent `logging.StreamHandler()` with `logging.Formatter("%(message)s")` so each emitted line is pure JSON for Google Cloud Logging `jsonPayload` ingestion.
2. **Audit log module (`backend/app/core/audit_log.py`)**:
   - `HASH_PREFIX_LENGTH = 16`
   - Helper `emit_security_event(*, event: str, severity: Literal["INFO", "WARNING"], ip_hash: str, user_id: uuid.UUID | None = None, account_hash: str | None = None, reason: str | None = None, scope: Literal["ip", "account"] | None = None, limiter: str | None = None, error_code: ErrorCode | None = None, retry_after: int | None = None) -> None`:
     - Builds a flat dict with `severity`, `logger="app.security"`, `event`, `ip_hash=ip_hash[:HASH_PREFIX_LENGTH]`, omitting `None` optional fields (truncating `account_hash` to `[:HASH_PREFIX_LENGTH]`, serializing `user_id` as `str(user_id)` and `error_code` as `error_code.value`).
     - Serializes with `json.dumps(payload, separators=(",", ":"), sort_keys=True)`.
     - Logs via `security_logger.info(line)` when `severity == "INFO"` or `security_logger.warning(line)` when `severity == "WARNING"`.
3. **Emission points (no duplicated logic, zero service-layer coupling to `Request`)**:
   - **`rate_limit.py`**:
     - Pass `limiter_name: str` into `_enforce(...)` (`"demo"`, `"register"`, `"login"`, `"refresh"`, `"audit_upload"`, `"executive_report"`, `"audit_export"`, `"batch_evaluation"`). On `retry_after is not None`, call `emit_security_event(event="rate_limit.rejected", severity="WARNING", scope="ip", limiter=limiter_name, error_code=error_code, retry_after=retry_after, ip_hash=client_key)` before raising `AppError`.
     - In `check_login_account_rate_limit(request, email)`: on `retry_after is not None`, call `emit_security_event(event="rate_limit.rejected", severity="WARNING", scope="account", limiter="login_account", error_code=ErrorCode.AUTH_RATE_LIMITED, retry_after=retry_after, ip_hash=_client_key(request), account_hash=account_key)` before raising `AppError`.
   - **`api/v1/endpoints/auth.py`** (which already has `request: Request` for `ip_hash`):
     - `register_user`: emits `auth.register.succeeded` (`INFO`, `user_id`) or on `AUTH_EMAIL_ALREADY_EXISTS` emits `auth.register.failed` (`WARNING`, `reason="email_already_exists"`, `account_hash`).
     - `login_user`: emits `auth.login.succeeded` (`INFO`, `user_id`) or on `AUTH_INVALID_CREDENTIALS` emits `auth.login.failed` (`WARNING`, `reason="invalid_credentials"`, `account_hash`).
     - `create_demo_session`: emits `auth.demo.succeeded` (`INFO`, `user_id`).
     - `refresh_session`: emits `auth.refresh.succeeded` (`INFO`, `user_id`) or on `AppError` maps `AUTH_TOKEN_INVALID -> "token_invalid"`, `AUTH_TOKEN_REVOKED -> "token_revoked"`, `AUTH_TOKEN_EXPIRED -> "token_expired"`, `AUTH_DEMO_SESSION_EXPIRED -> "demo_session_expired"` and emits `auth.refresh.failed` (`WARNING`, `reason`, plus `user_id` when resolved by `auth_service` — e.g., attach optional `user_id` attribute on `AppError` or return/log cleanly without leaking `user_id` in the HTTP response body!).
     - `logout_session`: `auth_service.logout_session` returns `row.user_id` (UUID) so the endpoint emits `auth.logout.succeeded` (`INFO`, `user_id`), or on `AUTH_TOKEN_INVALID` emits `auth.logout.failed` (`WARNING`, `reason="token_invalid"`).
   - **Important**: Keeping `user_id` out of `ErrorResponse` JSON body is mandatory; attaching internal context (e.g., `log_user_id: uuid.UUID | None = None` on `AppError` or a small internal helper) keeps HTTP responses 100% unchanged while giving `auth.refresh.failed` accurate `user_id` attribution on `token_revoked` / `token_expired` / `demo_session_expired`!
4. **SQL parameter redaction (`backend/app/core/database.py`)**:
   ```python
   @lru_cache
   def get_engine() -> AsyncEngine:
       return create_async_engine(
           get_settings().DATABASE_URL,
           pool_pre_ping=True,
           hide_parameters=True,
       )
   ```

### 4. CD Pinning & OpenAPI Prose Sync (`US4`)
- `.github/workflows/cd.yml`:
  - Add `WEB_RUNTIME_SERVICE_ACCOUNT: quantis-web-runner@${{ vars.GCP_PROJECT_ID }}.iam.gserviceaccount.com` under `env:`.
  - Add `--service-account="$WEB_RUNTIME_SERVICE_ACCOUNT"` to `gcloud run deploy quantis-web`.
- `backend/tests/unit/test_cicd_workflows.py`:
  - Add a test asserting `gcloud run deploy quantis-web` pins `--service-account="$WEB_RUNTIME_SERVICE_ACCOUNT"` pointing to `quantis-web-runner@${{ vars.GCP_PROJECT_ID }}.iam.gserviceaccount.com`.
- Run `python -m scripts.sync_openapi_docs` from `backend/` to regenerate `backend/app/openapi_docs.json` from `specs/openapi.yaml`.

## Verification Strategy
- Unit tests (DB-free):
  - `test_auth_service.py`: `normalize_client_ip` (IPv4, IPv6 `/64` collapse & distinct prefixes, compressed/expanded/uppercase/bracketed/zone-ID IPv6, IPv4-mapped IPv6 unwrapping, fallback strings), `SlidingWindowRateLimiter` (`retry_after`, `record`, `reset`, boundary cap), `hash_account_key` domain separation, `emit_security_event` JSON structure & zero-PII assertions.
  - `test_config.py`: `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW` and `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS` defaults and validation (`> 0`).
  - `test_database.py` (or existing unit module): `get_engine()` sets `hide_parameters=True` and `StatementError` redacts bound parameters.
  - `test_cicd_workflows.py`: `quantis-web` pins `WEB_RUNTIME_SERVICE_ACCOUNT`.
- Integration tests (`test_auth_endpoints.py` and rate-limit tests):
  - 50 requests from 50 IPv6 addresses in the same `/64` hit `429` after 10 attempts on `/auth/login`, and IPv6 `/64` grouping applies across `/auth/demo`, `/auth/register`, `/auth/refresh`, `/audits`, `/batches`, etc.
  - Distributed login attempts across 11 distinct IPv4 / distinct IPv6 `/64` networks targeting one normalized email (varying case/whitespace) receive `429 AUTH_RATE_LIMITED` + `Retry-After` on attempt 11 with zero DB queries and zero Argon2id work; valid login resets the bucket; unknown and demo accounts throttle identically.
  - `caplog` assertions on `app.security` verifying valid single-line JSON for every event in the catalog and asserting that test emails, raw IPs, passwords, and tokens never appear anywhere in emitted log records.
- Contract tests: `test_auth_openapi.py`, `test_operational_hardening_openapi.py`, `test_openapi_docs.py`.
- Full gates: `pytest -v` (coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`.
