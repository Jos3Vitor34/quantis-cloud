# Phase 0 Research: Authentication, Users & Recruiter Demo Login

**Feature**: `001-auth-and-demo-session`  
**Date**: 2026-10-24 (Updated: 2026-10-29 post-Phase 3 review)  
**Status**: Complete (All clarifications and technical decisions resolved)

---

## 1. Password Hashing Library, Argon2id Parameters & Cloud Run Memory Guard

- **Decision**:
  - Use `pwdlib[argon2]` (wrapping `argon2-cffi`) with standard OWASP-recommended Argon2id parameters (`time_cost=3`, `memory_cost=65536` [64 MiB], `parallelism=4`).
  - **Cloud Run Concurrency & Demo Memory Guard**: Wrap Argon2id hashing during demo session creation (`create_demo_session`) in `asyncio.Semaphore(2)` to cap concurrent hashing memory spikes at `~128 MiB` on `512 MiB` Cloud Run instances.
- **Rationale**:
  - Constitution Principle V mandates Argon2id via `pwdlib` or `passlib[argon2]`.
  - `passlib` is unmaintained and raises deprecation warnings on Python 3.12+ (`crypt` module removal in Python 3.13), whereas `pwdlib` is the modern, typed library officially recommended by FastAPI for Python 3.12+.
  - Argon2id provides resistance against both GPU cracking attacks and side-channel timing attacks.
  - Because each Argon2id hash operation allocates `64 MiB` (`memory_cost=65536`), bounding concurrent demo hashing with `asyncio.Semaphore(2)` guarantees that peak hashing memory never exceeds `~128 MiB` per container, leaving ample headroom for the Python runtime, FastAPI, and SQLAlchemy within a `512 MiB` Cloud Run instance.
- **Alternatives Considered**:
  - `passlib[argon2]`: Rejected due to upstream maintenance stagnation on Python 3.12+.
  - `bcrypt`: Rejected because Constitution Principle V explicitly mandates Argon2id.
  - Unbounded concurrent Argon2id calls: Rejected due to OOM risk on `512 MiB` Cloud Run containers under burst demo requests.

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

## 4. 1-Click Recruiter Demo Session Lifecycle, Hard 1-Hour TTL & Neon Free Tier Cleanup

- **Decision**:
  - `POST /api/v1/auth/demo` provisions a temporary `User` record with `email = f"demo-{uuid4()}@demo.quantis.local"`, a locked non-authenticatable password hash sentinel (a valid Argon2id hash of a discarded random secret guarded by `asyncio.Semaphore(2)` so standard login can never match), and `is_demo = True`.
  - `DEMO_SESSION_TTL_MINUTES=60` in `app/core/config.py` (`pydantic-settings`) is the canonical configuration source for the demo session lifetime, defaulting to 60 minutes (1 hour).
  - The demo user's maximum session lifetime is hard-capped at `user.created_at + timedelta(minutes=settings.DEMO_SESSION_TTL_MINUTES)`.
  - Initial `access_token` expiration is `min(now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES), user.created_at + timedelta(minutes=settings.DEMO_SESSION_TTL_MINUTES))`.
  - Initial and rotated `refresh_token.expires_at` for demo users is set to `user.created_at + timedelta(minutes=settings.DEMO_SESSION_TTL_MINUTES)` instead of the standard 7-day window.
  - Both `POST /api/v1/auth/refresh` and the `get_current_user` authentication dependency enforce `if user.is_demo and now >= user.created_at + timedelta(minutes=settings.DEMO_SESSION_TTL_MINUTES): raise 401 Unauthorized` (`AUTH_DEMO_SESSION_EXPIRED`).
  - **Demo User Lifecycle & Database Cleanup (Neon Free Tier)**: Expired demo sessions (`is_demo = True` where `created_at + DEMO_SESSION_TTL_MINUTES < now()`) MUST NOT accumulate indefinitely in Neon PostgreSQL. A post-MVP / maintenance architectural follow-up task is scheduled to introduce an automated cleanup worker or OIDC-authenticated Cloud Scheduler endpoint that deletes expired demo `users` rows (`WHERE is_demo = TRUE AND created_at + interval < now()`) and cascades (`ON DELETE CASCADE`) to their `refresh_tokens`.
- **Rationale**:
  - Guarantees FR-008, FR-009, and the edge case "Expired Demo Session Cleanup" so a demo session can never outlive `DEMO_SESSION_TTL_MINUTES` (60 minutes) from creation regardless of how many times `/auth/refresh` is called.
  - Using a locked random Argon2id hash preserves the `NOT NULL` database constraint on `users.hashed_password` while guaranteeing demo accounts cannot be accessed via `POST /api/v1/auth/login`.
  - Purging expired demo `users` and cascading to `refresh_tokens` via a scheduled post-MVP maintenance task prevents storage exhaustion on the Neon Serverless Free Tier (`0.5 GB` limit) without adding synchronous write latency to active user requests.
- **Alternatives Considered**:
  - Shared single static demo user account: Rejected because isolated per-evaluator demo user records (`is_demo = True`) prevent one recruiter's logout or token rotation from invalidating another recruiter's active evaluation session.
  - Indefinite retention of expired demo rows: Rejected to protect Neon Free Tier storage capacity.

---

## 5. Serverless-Compatible Rate Limiting for `POST /api/v1/auth/demo` & Cloud Run Ingress Guarantee

- **Decision**:
  - Implement an in-memory per-instance sliding-window rate limiter enforcing `DEMO_RATE_LIMIT_PER_HOUR=10` requests / hour / client IP on `POST /api/v1/auth/demo`, keyed by a SHA-256 hex digest of the client IP salted with `JWT_SECRET_KEY` (`hashlib.sha256(f"{client_ip}:{settings.JWT_SECRET_KEY}".encode()).hexdigest()`).
  - **Cloud Run Ingress & `X-Forwarded-For` Guarantee**: Confirm that GCP Cloud Run (via the Google Front End / GFE) strictly injects and appends the connecting client IP to the `X-Forwarded-For` header on all inbound requests.
  - **Serverless-Instance-Scoped FinOps Affirmation**: Reaffirm that keeping rate limiting serverless-instance-scoped in memory (without Redis/Memorystore) is explicitly acceptable for MVP and maintains full compliance with our Constitutional FinOps rules (Principle VI).
- **Rationale**:
  - Constitution Principle VI strictly forbids Memorystore (Redis), Cloud SQL, and Global HTTP Load Balancers / Cloud Armor to maintain $0 idle cost and `< $10/month` total spend.
  - GCP Cloud Run sits behind the Google Front End (GFE), which terminates external connections and guarantees that the real client IP is injected/appended to `X-Forwarded-For`.
  - Salting the client IP (`X-Forwarded-For` / `request.client.host` fallback) with `JWT_SECRET_KEY` avoids storing raw PII IP addresses in memory and requires no extra secret configuration variable.
  - Because Cloud Run scales horizontally up to `max-instances=2`, an in-memory per-instance sliding window allows a theoretical worst-case burst of up to $2\times$ (`20 requests/hour/IP` across 2 instances), which remains well within GCP FinOps and database free-tier guardrails without requiring Redis or an extra database round-trip query per request.
  - Returning `429 Too Many Requests` with a `Retry-After` header and standardized `ErrorResponse` (`error_code="AUTH_DEMO_RATE_LIMITED"`) fulfills FR-009 and SC-004.
- **Technical Debt & Maintenance Notes**:
  - In-memory sliding-window buckets remain instance-scoped across `max-instances=2` (acceptable by design for MVP under Principle VI). Future maintenance may add periodic TTL bucket eviction for long-lived container instances.
- **Alternatives Considered**:
  - Database-backed rate-limit table: Rejected to avoid adding a third table outside `data-model.md` and avoid extra write IOPS on Neon Serverless Free Tier during burst traffic.
  - Redis (`slowapi` with Redis backend): Rejected because Redis violates Constitution Principle VI (Forbidden hourly-billed idle resources).
  - Cloud Armor: Rejected because Cloud Armor requires a Global External Application Load Balancer (~$18+/month minimum), which is explicitly forbidden by Constitution Principle VI.

---

## 6. Preloaded Audit Samples Flag-Based Unlock (`is_demo = true`)

- **Decision**: Encode `is_demo: bool` in both the `User` database model (`users.is_demo`) and JWT access token payload (`claims["is_demo"]`), and expose it via `GET /api/v1/auth/me`.
- **Rationale**:
  - Fulfills FR-010 and Clarification #4: downstream audit endpoints in subsequent features will grant read-only access to preloaded sample `AuditJob` and `Anomaly` records whenever `current_user.is_demo == True` without duplicating database rows on every demo login.
- **Alternatives Considered**:
  - Cloning sample `AuditJob` and `Anomaly` rows into PostgreSQL on every demo login: Rejected per Clarification #4 to avoid database bloat and keep demo login latency well under the `< 3s` target (SC-001).
