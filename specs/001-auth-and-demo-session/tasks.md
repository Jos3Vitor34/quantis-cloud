---
description: "Dependency-ordered task list for Feature 001: Authentication, Users & Recruiter Demo Login"
---

# Tasks: Authentication, Users & Recruiter Demo Login

**Input**: Design documents from `/specs/001-auth-and-demo-session/`  
**Prerequisites**: [plan.md](./plan.md) (required), [spec.md](./spec.md) (required), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/openapi.yaml](./contracts/openapi.yaml), [quickstart.md](./quickstart.md)  
**Tests**: Strict Red-Green-Refactor TDD is MANDATORY per Constitution Principle III and feature specification (`FR-011`, `SC-005`). Within every user story phase, test tasks MUST be authored and verified to fail before implementing application logic.  
**Organization**: Tasks are grouped by phase and user story (`US1`, `US2`, `US3`) to enable independent implementation, testing, and incremental MVP delivery.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (operates on distinct files with no unmet dependencies)
- **[Story]**: Maps the task to a specific user story (`[US1]`, `[US2]`, `[US3]`)
- Every task includes an explicit repository-relative file path and verbatim constraints from `data-model.md` and `contracts/openapi.yaml`

---

## Phase 1: Setup (Shared Monorepo Infrastructure)

**Purpose**: Initialize the canonical `quantis-cloud` monorepo structure, Python 3.12 backend package, React + TypeScript + Vite frontend package, environment templates, and pre-commit security hooks.

- [x] T001 Create canonical backend and frontend project directory structure per plan in `backend/app/__init__.py` and `frontend/src/main.tsx`
- [x] T002 Initialize Python 3.12 backend dependencies (`fastapi`, `pydantic[email]`, `pydantic-settings`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `pwdlib[argon2]`, `pyjwt`, `httpx`, `pytest`, `pytest-asyncio`, `ruff`, `mypy`) and strict linter/typecheck configuration in `backend/pyproject.toml`
- [x] T003 [P] Initialize React 18 + TypeScript 5 + Vite + Tailwind CSS + React Router (`react-router-dom`) + Vitest frontend dependencies and scripts in `frontend/package.json` and `frontend/tsconfig.json`
- [x] T004 [P] Create environment variables template (`ENV`, `DATABASE_URL`, `JWT_SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES=15`, `REFRESH_TOKEN_EXPIRE_DAYS=7`, `DEMO_SESSION_TTL_MINUTES=60`, `DEMO_RATE_LIMIT_PER_HOUR=10`) in `.env.example`
- [x] T005 [P] Configure local PostgreSQL 16 service, `quantis-api`, and `quantis-web` containers in `docker-compose.yml`, `backend/Dockerfile`, and `frontend/Dockerfile`
- [x] T006 [P] Configure `gitleaks` and `ruff` git hooks per Constitution Principle V in `.pre-commit-config.yaml`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core configuration, database session infrastructure, shared `User` and `RefreshToken` SQLAlchemy 2.0 models, Alembic migration, cryptographic primitives, Pydantic v2 schemas, and test fixtures that MUST be complete before any user story begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [x] T007 Implement environment settings loader with `pydantic-settings` (`ENV`, `DATABASE_URL`, `JWT_SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES=15`, `REFRESH_TOKEN_EXPIRE_DAYS=7`, `DEMO_SESSION_TTL_MINUTES=60`, `DEMO_RATE_LIMIT_PER_HOUR=10`) in `backend/app/core/config.py`
- [x] T008 [P] Implement SQLAlchemy 2.0 `DeclarativeBase` and UTC timestamp mixins in `backend/app/models/base.py`
- [x] T009 [P] Configure SQLAlchemy 2.0 `AsyncEngine`, `async_sessionmaker`, and `get_db_session` dependency in `backend/app/core/database.py`
- [x] T010 Create `User` model (`users` table) with verbatim constraints (`id`: `UUID, Nullable: NO, Default: uuid4(), Primary Key`; `email`: `VARCHAR(255), Nullable: NO, UNIQUE, INDEX (ix_users_email)`; `hashed_password`: `VARCHAR(255), Nullable: NO, Non-empty Argon2id string ($argon2id$...)`; `is_demo`: `BOOLEAN, Nullable: NO, Default: false, INDEX (ix_users_is_demo)`; `created_at`: `TIMESTAMPTZ, Nullable: NO, Default: now() UTC`; `updated_at`: `TIMESTAMPTZ, Nullable: NO, Default: now() UTC, Auto-updated on row modification`) in `backend/app/models/user.py`
- [x] T011 Create `RefreshToken` model (`refresh_tokens` table) with verbatim constraints (`id`: `UUID, Nullable: NO, Default: uuid4(), Primary Key`; `user_id`: `UUID, Nullable: NO, Foreign Key (users.id, ON DELETE CASCADE), INDEX`; `token_hash`: `VARCHAR(64), Nullable: NO, UNIQUE, INDEX (ix_refresh_tokens_token_hash)`; `expires_at`: `TIMESTAMPTZ, Nullable: NO`; `revoked_at`: `TIMESTAMPTZ, Nullable: YES, Default: NULL`; `created_at`: `TIMESTAMPTZ, Nullable: NO, Default: now() UTC`) in `backend/app/models/refresh_token.py` and export models in `backend/app/models/__init__.py`
- [x] T012 Configure async Alembic environment and generate initial migration `0001_create_users_and_refresh_tokens` in `backend/alembic.ini`, `backend/alembic/env.py`, and `backend/alembic/versions/0001_create_users_and_refresh_tokens.py`
- [x] T013 [P] Write failing unit tests for Argon2id password hashing (`$argon2id$`), JWT access token encoding/decoding (`sub`, `email`, `is_demo`, `iat`, `exp`, `jti`, `type="access"`), and SHA-256 refresh token hashing in `backend/tests/unit/test_security.py`
- [x] T014 Implement Argon2id hashing (`pwdlib[argon2]` with `time_cost=3, memory_cost=65536, parallelism=4`), `PyJWT` (`HS256`) token creation/verification, and `secrets.token_urlsafe(48)` + SHA-256 hex digest helpers in `backend/app/core/security.py`
- [x] T015 [P] Create `UserResponse` Pydantic v2 schema with verbatim constraints (`id, email, is_demo, created_at, updated_at: Read-only profile; strictly excludes hashed_password`) in `backend/app/schemas/user.py`
- [x] T016 [P] Create `TokenResponse` (`access_token, refresh_token, token_type="bearer", expires_in in seconds (900 default for 15m access token), includes UserResponse`), `MessageResponse`, and `ErrorResponse` (`detail: str` and `error_code` enum: `AUTH_EMAIL_ALREADY_EXISTS`, `AUTH_INVALID_CREDENTIALS`, `AUTH_TOKEN_INVALID`, `AUTH_TOKEN_EXPIRED`, `AUTH_TOKEN_REVOKED`, `AUTH_DEMO_SESSION_EXPIRED`, `AUTH_DEMO_RATE_LIMITED`, `VALIDATION_ERROR`) schemas in `backend/app/schemas/auth.py`
- [x] T017 Implement `get_current_user` FastAPI Bearer JWT dependency (verifies JWT signature, expiration, `type == "access"`, database user existence, and enforces `if user.is_demo and now_utc >= user.created_at + timedelta(hours=1): raise 401 AUTH_DEMO_SESSION_EXPIRED`) in `backend/app/api/deps.py`
- [x] T018 Setup FastAPI application factory, standardized `ErrorResponse` exception handlers (including `RequestValidationError` mapped to `422` `ErrorResponse` with `error_code="VALIDATION_ERROR"`), CORS middleware, and API v1 router registration in `backend/app/api/v1/router.py` and `backend/app/main.py`
- [x] T019 [P] Configure async `pytest` fixtures (`AsyncSession` test isolation and `httpx.AsyncClient` ASGI test client) in `backend/tests/conftest.py`
- [x] T020 [P] Create mirrored TypeScript authentication interfaces (`UserResponse`, `TokenResponse`, `UserRegisterRequest`, `UserLoginRequest`, `RefreshRequest`, `LogoutRequest`, `ErrorResponse`) matching `specs/openapi.yaml` in `frontend/src/types/auth.ts`

**Checkpoint**: Foundation ready — database models, security primitives, base schemas, and test harness are in place. User Story phases can now proceed.

---

## Phase 3: User Story 1 - 1-Click Recruiter Demo Login (Priority: P1) 🎯 MVP

**Goal**: Allow technical recruiters or evaluators to launch an isolated, temporary demo session (`is_demo = true`) with a single click, enforcing a `10 requests/hour/IP` rate limit and a hard `1-hour session TTL`, and exposing `GET /api/v1/auth/me` with `is_demo = true` to unlock preloaded audit samples without duplicating sample rows.

**Independent Test**: Trigger `POST /api/v1/auth/demo` from an unauthenticated client, verify `200 OK` with `TokenResponse` (`user.is_demo == true`), call `GET /api/v1/auth/me` with the issued `access_token` to confirm profile retrieval, verify that demo sessions past `created_at + 1 hour` are rejected with `401 AUTH_DEMO_SESSION_EXPIRED`, and verify that the 11th request within 1 hour from the same IP is blocked with `429 AUTH_DEMO_RATE_LIMITED` and a `Retry-After` header.

### Tests for User Story 1 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T021 [P] [US1] Write contract tests validating `POST /api/v1/auth/demo` and `GET /api/v1/auth/me` request/response schemas and status codes (`200`, `401`, `429`) against `specs/openapi.yaml` in `backend/tests/contract/test_auth_openapi.py`
- [x] T022 [P] [US1] Write unit tests for demo user provisioning (`email = demo-<uuid>@demo.quantis.local`, locked Argon2id hash, `is_demo = True`, `refresh_token.expires_at = user.created_at + 1 hour`) and sliding-window IP rate limiter (`10 requests/hour/IP`) in `backend/tests/unit/test_auth_service.py`
- [x] T023 [P] [US1] Write integration tests for `POST /api/v1/auth/demo` (`< 3s` execution, `is_demo = true` claim, 11th request `429 Too Many Requests` with `Retry-After` header) and `GET /api/v1/auth/me` (valid token `200 OK`, expired demo 1h TTL `401 AUTH_DEMO_SESSION_EXPIRED`) in `backend/tests/integration/test_auth_endpoints.py`

### Implementation for User Story 1 (Green & Refactor Phase)

- [x] T024 [P] [US1] Implement serverless-compatible sliding-window rate limiter dependency (`10 requests / hour / SHA-256 hashed client IP`, returning `429 Too Many Requests` with `Retry-After` header and `error_code="AUTH_DEMO_RATE_LIMITED"`) in `backend/app/core/rate_limit.py`
- [x] T025 [US1] Implement `create_demo_session` service method (provisions isolated `User` with `email=f"demo-{uuid4()}@demo.quantis.local"`, locked random Argon2id password hash, `is_demo=True`, issues 15m JWT `access_token` with `is_demo=True` claim and SHA-256 hashed `RefreshToken` capped at `user.created_at + timedelta(hours=1)`) in `backend/app/services/auth_service.py`
- [x] T026 [US1] Implement `POST /api/v1/auth/demo` and `GET /api/v1/auth/me` endpoints in `backend/app/api/v1/endpoints/auth.py`
- [x] T027 [P] [US1] Implement `createDemoSession` and `getCurrentUser` API client methods in `frontend/src/services/authApi.ts`
- [x] T028 [US1] Implement `AuthContext` demo session state and `DemoSessionBanner` component displaying `is_demo = true` evaluation mode and 1-hour TTL notice in `frontend/src/context/AuthContext.tsx` and `frontend/src/components/DemoSessionBanner.tsx`
- [x] T029 [US1] Implement `LoginPage` featuring the prominent 1-Click Recruiter Demo Login button and instant redirect to the preloaded sample audit workspace in `frontend/src/pages/LoginPage.tsx`
- [x] T030 [US1] Write frontend component test verifying 1-Click Recruiter Demo button triggers `createDemoSession` and establishes an active demo session in `frontend/tests/AuthFlow.test.tsx`

**Checkpoint**: User Story 1 (MVP) is complete and independently testable — evaluators can launch a rate-limited, 1-hour time-boxed demo session in 1 click.

---

## Phase 4: User Story 2 - Standard User Registration & Login (Priority: P2)

**Goal**: Enable financial analysts and auditors to register a persistent account (`is_demo = false`) via `POST /api/v1/auth/register` with normalized email and Argon2id password hashing, and sign in via `POST /api/v1/auth/login` to receive a 15-minute access token and 7-day revocable refresh token.

**Independent Test**: Register a new account via `POST /api/v1/auth/register` with `"  Analyst@Quantis.io "` and a valid password (`8–128` chars), verify `201 Created` returns `UserResponse` (`email="analyst@quantis.io"`, `is_demo=false`, no `hashed_password`), verify duplicate email returns `409 AUTH_EMAIL_ALREADY_EXISTS`, sign in via `POST /api/v1/auth/login` to receive `200 OK` with `TokenResponse`, and verify invalid credentials or demo user login attempts return `401 AUTH_INVALID_CREDENTIALS`.

### Tests for User Story 2 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T031 [P] [US2] Write contract tests validating `POST /api/v1/auth/register` (`201`, `409`, `422`) and `POST /api/v1/auth/login` (`200`, `401`, `422`) schemas against `specs/openapi.yaml` in `backend/tests/contract/test_auth_openapi.py`
- [x] T032 [P] [US2] Write unit tests for email normalization (`strip().lower()`), password length/complexity validation (`min_length=8, max_length=128`), duplicate email conflict detection, and standard user login verification (including blocking `is_demo=True` users from password login) in `backend/tests/unit/test_auth_service.py`
- [x] T033 [P] [US2] Write integration tests for `POST /api/v1/auth/register` and `POST /api/v1/auth/login` covering happy path, case-insensitive email collisions, weak password rejection (`422`), and non-enumerating `401 AUTH_INVALID_CREDENTIALS` responses in `backend/tests/integration/test_auth_endpoints.py`

### Implementation for User Story 2 (Green & Refactor Phase)

- [x] T034 [P] [US2] Implement `UserRegisterRequest` (`email: Valid RFC 5322 / EmailStr, normalized via strip().lower(), max 255 chars`; `password: str, min_length=8, max_length=128, must contain at least one letter and one digit`) and `UserLoginRequest` (`email: lenient email format check—case-normalized via strip().lower(), max 255 chars, basic "@" shape rather than strict RFC EmailStr—so .local demo addresses reach credential verification and yield 401 AUTH_INVALID_CREDENTIALS instead of 422`; `password: str, min_length=1, max_length=128`) Pydantic v2 schemas in `backend/app/schemas/auth.py`
- [x] T035 [US2] Implement `register_user` and `authenticate_user` service methods (enforcing email normalization, uniqueness check raising `409 AUTH_EMAIL_ALREADY_EXISTS`, Argon2id hashing, demo account login isolation, and 7-day `RefreshToken` creation) in `backend/app/services/auth_service.py`
- [x] T036 [US2] Implement `POST /api/v1/auth/register` (`201 Created`) and `POST /api/v1/auth/login` (`200 OK`) endpoints in `backend/app/api/v1/endpoints/auth.py`
- [x] T037 [P] [US2] Implement `registerUser` and `loginUser` API client methods in `frontend/src/services/authApi.ts`
- [x] T038 [US2] Implement standard email/password login form in `frontend/src/pages/LoginPage.tsx` and user registration page with client-side validation and error handling in `frontend/src/pages/RegisterPage.tsx`
- [x] T039 [US2] Write frontend component tests for user registration and standard email/password sign-in flows in `frontend/tests/AuthFlow.test.tsx`

### Post-Phase 4 Hardening (DoS Resilience, Contract Parity & Error Sanitization)

- [x] T039a [P] [US2] Write failing unit, contract, and integration tests for (1) `POST /api/v1/auth/register` (`10 req/hour/IP`) and `POST /api/v1/auth/login` (`10 req/minute/IP`) sliding-window rate limiting returning `429 AUTH_RATE_LIMITED` with `Retry-After` header, (2) `SlidingWindowRateLimiter` `max_keys=10_000` oldest-key eviction cap, (3) `_run_password_op` semaphore acquisition timeout (`2.0s` -> `429 AUTH_RATE_LIMITED` with `Retry-After: 5`), (4) `UserLoginRequest.email` schema parity (`pattern: '^[^@\s]{1,64}@[^@\s]+$'`, no `format: email`), and (5) sanitized `422 VALIDATION_ERROR` detail messages that never echo raw regex patterns in `backend/tests/unit/test_auth_service.py`, `backend/tests/contract/test_auth_openapi.py`, and `backend/tests/integration/test_auth_endpoints.py`
- [x] T039b [US2] Implement `AUTH_RATE_LIMITED` in `ErrorCode` (`backend/app/schemas/auth.py` and `frontend/src/types/auth.ts`), `REGISTER_RATE_LIMIT_PER_HOUR=10`, `LOGIN_RATE_LIMIT_PER_MINUTE=10`, and `PASSWORD_OP_TIMEOUT_SECONDS=2.0` in `backend/app/core/config.py`, `max_keys=10_000` bounded eviction and `enforce_register_rate_limit` / `enforce_login_rate_limit` dependencies in `backend/app/core/rate_limit.py` and `backend/app/api/v1/endpoints/auth.py`, `asyncio.timeout` semaphore guard in `backend/app/services/auth_service.py`, `Field(max_length=255, pattern=r"^[^@\s]{1,64}@[^@\s]+$")` on `LoginEmail` in `backend/app/schemas/auth.py`, and human-readable `string_pattern_mismatch` sanitization in `backend/app/main.py`

**Checkpoint**: User Stories 1 AND 2 (including Post-Phase 4 DoS & contract hardening) both work independently — evaluators can use 1-Click Demo and analysts can register and sign in with persistent accounts.

---

## Phase 5: User Story 3 - Seamless Session Renewal & Secure Logout (Priority: P3)

**Goal**: Maintain active user sessions via single-use `refresh_token` rotation (`POST /api/v1/auth/refresh`) that immediately revokes the used refresh token and issues a new token pair (while enforcing the 1-hour hard TTL cap for demo accounts), and support explicit session termination via `POST /api/v1/auth/logout`.

**Independent Test**: Submit a valid `refresh_token` to `POST /api/v1/auth/refresh`, verify `200 OK` returns a newly rotated `access_token` and `refresh_token`, verify re-submitting the old `refresh_token` returns `401 AUTH_TOKEN_REVOKED`, submit the new `refresh_token` to `POST /api/v1/auth/logout` (`200 OK`), and verify subsequent renewal with the logged-out token returns `401 AUTH_TOKEN_REVOKED`.

### Tests for User Story 3 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T040 [P] [US3] Write contract tests validating `POST /api/v1/auth/refresh` (`200`, `401`, `422`) and `POST /api/v1/auth/logout` (`200`, `401`, `422`) schemas against `specs/openapi.yaml` in `backend/tests/contract/test_auth_openapi.py`
- [x] T041 [P] [US3] Write unit tests for atomic single-use refresh token rotation (`revoked_at = now_utc`), replay rejection of rotated/revoked/expired tokens, demo session 1-hour TTL refresh expiration enforcement, and explicit token revocation on logout in `backend/tests/unit/test_auth_service.py`
- [x] T042 [P] [US3] Write integration tests for `POST /api/v1/auth/refresh` (rotation, replay rejection, demo TTL boundary rejection) and `POST /api/v1/auth/logout` in `backend/tests/integration/test_auth_endpoints.py`

### Implementation for User Story 3 (Green & Refactor Phase)

- [x] T043 [P] [US3] Implement `RefreshRequest` (`refresh_token: Non-empty str (min_length=16, max_length=256)`) and `LogoutRequest` (`refresh_token: Non-empty str (min_length=16, max_length=256)`) Pydantic v2 schemas in `backend/app/schemas/auth.py`
- [x] T044 [US3] Implement `refresh_session` (atomic verification of `revoked_at IS NULL` and `now_utc < expires_at`, demo 1h TTL check `now_utc < user.created_at + timedelta(hours=1)`, setting `revoked_at = now_utc` on used token, and issuing new `access_token` + `RefreshToken`) and `logout_session` (setting `revoked_at = now_utc`) in `backend/app/services/auth_service.py`
- [x] T045 [US3] Implement `POST /api/v1/auth/refresh` and `POST /api/v1/auth/logout` endpoints in `backend/app/api/v1/endpoints/auth.py`
- [x] T046 [US3] Implement automatic `401` interceptor token refresh rotation and `logoutSession` client logic in `frontend/src/services/authApi.ts` and `frontend/src/context/AuthContext.tsx`
- [x] T047 [US3] Write frontend tests for automatic refresh token rotation and explicit logout session clearing in `frontend/tests/AuthFlow.test.tsx`

**Checkpoint**: All 3 user stories (`US1`, `US2`, `US3`) are complete and independently verified.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Enforce Constitution Principle I, II, III, and V quality gates across the full stack and verify end-to-end compliance with `quickstart.md` and `specs/openapi.yaml`.

- [x] T048 [P] Verify 100% OpenAPI schema parity between FastAPI generated `/openapi.json`, `specs/001-auth-and-demo-session/contracts/openapi.yaml`, and canonical `specs/openapi.yaml` (confirming `422` responses map to `ErrorResponse` with `VALIDATION_ERROR` and zero raw FastAPI `HTTPValidationError` schemas remain) in `backend/tests/contract/test_auth_openapi.py`
- [x] T049 [P] Execute backend static analysis and formatting gates (`ruff check .`, `ruff format --check .`, `mypy app tests`) and resolve any findings across `backend/app/` and `backend/tests/`
- [x] T050 [P] Execute frontend static analysis and test gates (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`) and resolve any findings across `frontend/src/` and `frontend/tests/`
- [x] T051 Execute full `pytest` suite (`unit`, `contract`, `integration`) and validate all end-to-end scenarios documented in `specs/001-auth-and-demo-session/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

```mermaid
flowchart TD
    P1["Phase 1: Setup (T001–T006)"] --> P2["Phase 2: Foundational (T007–T020)"]
    P2 --> US1["Phase 3: US1 - 1-Click Recruiter Demo (P1 MVP) (T021–T030)"]
    P2 --> US2["Phase 4: US2 - Standard Registration & Login (P2) (T031–T039)"]
    P2 --> US3["Phase 5: US3 - Session Renewal & Logout (P3) (T040–T047)"]
    US1 --> P6["Phase 6: Polish & Verification (T048–T051)"]
    US2 --> P6
    US3 --> P6
```

- **Phase 1 (Setup)**: No dependencies — can start immediately.
- **Phase 2 (Foundational)**: Depends on Phase 1 — **BLOCKS** all user stories (`US1`, `US2`, `US3`).
- **Phase 3 (`US1` - P1 MVP)**: Depends on Phase 2 completion. No dependency on `US2` or `US3`.
- **Phase 4 (`US2` - P2)**: Depends on Phase 2 completion. Independently testable from `US1`.
- **Phase 5 (`US3` - P3)**: Depends on Phase 2 completion. Can be tested using tokens issued by either `US1` (`/auth/demo`) or `US2` (`/auth/login`).
- **Phase 6 (Polish)**: Depends on completion of `US1`, `US2`, and `US3`.

### Within Each User Story (Strict Red-Green-Refactor TDD)

1. **Red Phase**: Write contract, unit, and integration tests FIRST (`T021–T023` for `US1`, `T031–T033` for `US2`, `T040–T042` for `US3`) and run `pytest` to confirm they fail for the expected reason.
2. **Green Phase**: Implement schemas/rate-limiters → service methods (`auth_service.py`) → FastAPI endpoints (`auth.py`) → frontend client & UI components until all tests pass.
3. **Refactor Phase**: Clean up code while keeping all tests green and static analyzers (`ruff`, `mypy`, `eslint`, `tsc`) clean.

---

## Parallel Execution Examples

### Example 1: Phase 2 Foundational Parallelization

```bash
# After T007–T009 complete, run independent foundational tasks in parallel:
Task T013: "Write failing unit tests for Argon2id, JWT, and SHA-256 in backend/tests/unit/test_security.py"
Task T015: "Create UserResponse Pydantic v2 schema in backend/app/schemas/user.py"
Task T016: "Create TokenResponse, MessageResponse, and ErrorResponse schemas in backend/app/schemas/auth.py"
Task T019: "Configure async pytest fixtures in backend/tests/conftest.py"
Task T020: "Create mirrored TypeScript authentication interfaces in frontend/src/types/auth.ts"
```

### Example 2: User Story 1 (MVP) Parallelization

```bash
# 1. Author all US1 Red-Phase tests in parallel:
Task T021: "Write contract tests for POST /api/v1/auth/demo and GET /api/v1/auth/me in backend/tests/contract/test_auth_openapi.py"
Task T022: "Write unit tests for demo user provisioning and IP rate limiter in backend/tests/unit/test_auth_service.py"
Task T023: "Write integration tests for POST /api/v1/auth/demo and GET /api/v1/auth/me in backend/tests/integration/test_auth_endpoints.py"

# 2. Implement independent backend rate limiter and frontend API client in parallel:
Task T024: "Implement serverless sliding-window rate limiter in backend/app/core/rate_limit.py"
Task T027: "Implement createDemoSession and getCurrentUser API client methods in frontend/src/services/authApi.ts"
```

### Example 3: User Story 2 Parallelization

```bash
# 1. Author all US2 Red-Phase tests in parallel:
Task T031: "Write contract tests for POST /api/v1/auth/register and POST /api/v1/auth/login in backend/tests/contract/test_auth_openapi.py"
Task T032: "Write unit tests for email normalization, password validation, and login in backend/tests/unit/test_auth_service.py"
Task T033: "Write integration tests for POST /api/v1/auth/register and POST /api/v1/auth/login in backend/tests/integration/test_auth_endpoints.py"

# 2. Implement backend request schemas and frontend API client methods in parallel:
Task T034: "Implement UserRegisterRequest and UserLoginRequest schemas in backend/app/schemas/auth.py"
Task T037: "Implement registerUser and loginUser API client methods in frontend/src/services/authApi.ts"
```

### Example 4: User Story 3 Parallelization

```bash
# 1. Author all US3 Red-Phase tests in parallel:
Task T040: "Write contract tests for POST /api/v1/auth/refresh and POST /api/v1/auth/logout in backend/tests/contract/test_auth_openapi.py"
Task T041: "Write unit tests for single-use refresh rotation and logout in backend/tests/unit/test_auth_service.py"
Task T042: "Write integration tests for POST /api/v1/auth/refresh and POST /api/v1/auth/logout in backend/tests/integration/test_auth_endpoints.py"
```

---

## Implementation Strategy

### 1. MVP First (User Story 1 Only)
1. Complete **Phase 1: Setup** (`T001–T006`).
2. Complete **Phase 2: Foundational** (`T007–T020`).
3. Complete **Phase 3: User Story 1 - 1-Click Recruiter Demo Login** (`T021–T030`).
4. **STOP and VALIDATE**: Run `pytest` and Scenario 1 in [quickstart.md](./quickstart.md) to verify that a recruiter can launch an isolated, rate-limited, 1-hour time-boxed demo session in under 3 seconds.

### 2. Incremental Delivery
1. **Increment 1 (MVP)**: Setup + Foundational + `US1` (`POST /api/v1/auth/demo` + `GET /api/v1/auth/me` + 1-Click Demo UI).
2. **Increment 2**: `US2` (`POST /api/v1/auth/register` + `POST /api/v1/auth/login` + Register/Login UI).
3. **Increment 3**: `US3` (`POST /api/v1/auth/refresh` + `POST /api/v1/auth/logout` + automatic token rotation & logout UI).
4. **Increment 4**: Phase 6 Polish (`ruff`, `mypy`, `eslint`, `tsc`, full OpenAPI contract parity check).
