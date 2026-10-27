# Phase 0 Research: Authentication, Users & Recruiter Demo Login

**Feature**: `001-auth-and-demo-session`  
**Date**: 2026-10-24  
**Status**: Complete (All clarifications and technical decisions resolved)

---

## 1. Password Hashing Library & Argon2id Parameters

- **Decision**: Use `pwdlib[argon2]` (wrapping `argon2-cffi`) with standard OWASP-recommended Argon2id parameters (`time_cost=3`, `memory_cost=65536` [64 MiB], `parallelism=4`).
- **Rationale**:
  - Constitution Principle V mandates Argon2id via `pwdlib` or `passlib[argon2]`.
  - `passlib` is unmaintained and raises deprecation warnings on Python 3.12+ (`crypt` module removal in Python 3.13), whereas `pwdlib` is the modern, typed library officially recommended by FastAPI for Python 3.12+.
  - Argon2id provides resistance against both GPU cracking attacks and side-channel timing attacks.
- **Alternatives Considered**:
  - `passlib[argon2]`: Rejected due to upstream maintenance stagnation on Python 3.12+.
  - `bcrypt`: Rejected because Constitution Principle V explicitly mandates Argon2id.

---

## 2. JWT Access Tokens & Hashed Refresh Token Storage

- **Decision**:
  - **Access Tokens**: Signed JWTs using `PyJWT` (`HS256` with a high-entropy `JWT_SECRET_KEY` injected via `pydantic-settings` from GCP Secret Manager in production / `.env` locally). Default expiration: `15 minutes` (`ACCESS_TOKEN_EXPIRE_MINUTES=15`). Claims: `sub` (UUID string of `user.id`), `email` (`user.email`), `is_demo` (`bool`), `iat` (issued-at timestamp), `exp` (expiration timestamp), `jti` (unique token ID), and `type` (`"access"`).
  - **Refresh Tokens**: Cryptographically random opaque tokens generated via `secrets.token_urlsafe(48)` (384 bits of entropy). Stored in PostgreSQL (`refresh_tokens` table) exclusively as a SHA-256 hex digest (`hashlib.sha256(raw_token.encode()).hexdigest()`), paired with `user_id`, `expires_at`, `revoked_at`, and `created_at`.
- **Rationale**:
  - High-entropy random tokens (384 bits) cannot be brute-forced offline; hashing with SHA-256 enables $O(1)$ indexed database lookups (`WHERE token_hash = :token_hash`) without exposing raw tokens at rest (satisfying FR-005) and avoids expensive Argon2id CPU spikes on every token refresh.
  - Storing `revoked_at` (nullable timestamp) rather than deleting rows immediately allows detecting replay of already-rotated/revoked refresh tokens and auditing session lifecycles.
- **Alternatives Considered**:
  - Stateless JWT Refresh Tokens without DB state: Rejected because FR-005, FR-006, and FR-007 require server-side revocation and single-use rotation.
  - Hashing Refresh Tokens with Argon2id: Rejected because Argon2id is salted and non-deterministic, preventing indexed lookup by token hash unless an external token ID is parsed from a composite string, while adding unnecessary CPU overhead for 384-bit random strings.

---

## 3. Refresh Token Transport & Single-Use Rotation

- **Decision**: Transmit `refresh_token` in JSON request and response bodies (`TokenResponse`, `RefreshRequest`, `LogoutRequest`) and perform atomic single-use rotation on `POST /api/v1/auth/refresh`.
- **Rationale**:
  - Directly fulfills the clarified specification requirement and simplifies cross-origin SPA deployment between `quantis-web` and `quantis-api` on separate Cloud Run service URLs (`*.run.app`) without third-party cookie blocking issues in modern browsers.
  - During `POST /api/v1/auth/refresh`, the existing `RefreshToken` record is verified (`revoked_at IS NULL` and `expires_at > now`), marked `revoked_at = now`, and a new `RefreshToken` row + fresh `access_token` are committed in the same database transaction.
- **Alternatives Considered**:
  - `HttpOnly` Cookies: Rejected per Session 2026-10-24 clarification and cross-origin Cloud Run `.run.app` public suffix cookie restrictions.

---

## 4. 1-Click Recruiter Demo Session Lifecycle & Hard 1-Hour TTL

- **Decision**:
  - `POST /api/v1/auth/demo` provisions a temporary `User` record with `email = f"demo-{uuid4()}@demo.quantis.local"`, a locked non-authenticatable password hash sentinel (a valid Argon2id hash of a discarded random secret so standard login can never match), and `is_demo = True`.
  - The demo user's maximum session lifetime is hard-capped at `user.created_at + timedelta(hours=1)`.
  - Initial `access_token` expiration is `min(now + 15 minutes, user.created_at + 1 hour)`.
  - Initial and rotated `refresh_token.expires_at` for demo users is set to `user.created_at + timedelta(hours=1)` instead of the standard 7-day window.
  - Both `POST /api/v1/auth/refresh` and the `get_current_user` authentication dependency enforce `if user.is_demo and now >= user.created_at + timedelta(hours=1): raise 401 Unauthorized`.
- **Rationale**:
  - Guarantees FR-008, FR-009, and the edge case "Expired Demo Session Cleanup" so a demo session can never outlive 1 hour from creation regardless of how many times `/auth/refresh` is called.
  - Using a locked random Argon2id hash preserves the `NOT NULL` database constraint on `users.hashed_password` while guaranteeing demo accounts cannot be accessed via `POST /api/v1/auth/login`.
- **Alternatives Considered**:
  - Shared single static demo user account: Rejected because isolated per-evaluator demo user records (`is_demo = True`) prevent one recruiter's logout or token rotation from invalidating another recruiter's active evaluation session.

---

## 5. Serverless-Compatible Rate Limiting for `POST /api/v1/auth/demo`

- **Decision**: Implement a sliding-window rate limiter enforcing `10 requests / hour / client IP` on `POST /api/v1/auth/demo` using an injectable rate-limiter dependency backed by a lightweight sliding-window store (PostgreSQL/in-memory hybrid keyed by SHA-256 hashed client IP).
- **Rationale**:
  - Constitution Principle VI strictly forbids Memorystore (Redis) to maintain $0 idle cost.
  - Hashing the client IP (`X-Forwarded-For` first hop on Cloud Run / `request.client.host` fallback) with a server secret avoids storing raw PII IP addresses while accurately enforcing the 10 creations/hour/IP limit across serverless invocations.
  - Returning `429 Too Many Requests` with a `Retry-After` header and standardized error body fulfills FR-009 and SC-004.
- **Alternatives Considered**:
  - Redis (`slowapi` with Redis backend): Rejected because Redis violates Constitution Principle VI (Forbidden hourly-billed idle resources).
  - Cloud Armor: Rejected because Cloud Armor requires a Global External Application Load Balancer (~$18+/month minimum), which is explicitly forbidden by Constitution Principle VI.

---

## 6. Preloaded Audit Samples Flag-Based Unlock (`is_demo = true`)

- **Decision**: Encode `is_demo: bool` in both the `User` database model (`users.is_demo`) and JWT access token payload (`claims["is_demo"]`), and expose it via `GET /api/v1/auth/me`.
- **Rationale**:
  - Fulfills FR-010 and Clarification #4: downstream audit endpoints in subsequent features will grant read-only access to preloaded sample `AuditJob` and `Anomaly` records whenever `current_user.is_demo == True` without duplicating database rows on every demo login.
- **Alternatives Considered**:
  - Cloning sample `AuditJob` and `Anomaly` rows into PostgreSQL on every demo login: Rejected per Clarification #4 to avoid database bloat and keep demo login latency well under the `< 3s` target (SC-001).
