# Implementation Plan: Authentication, Users & Recruiter Demo Login

**Branch**: `001-auth-and-demo-session` | **Date**: 2026-10-24 (Updated: 2026-10-29 post-Phase 4 review) | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/001-auth-and-demo-session/spec.md`

## Summary

Implement the foundational authentication, user management, and 1-Click Recruiter Demo session subsystem for Quantis Cloud (`001-auth-and-demo-session`). The backend (`quantis-api` on FastAPI + SQLAlchemy 2.0 Async + PostgreSQL) exposes six contract-first REST endpoints (`/api/v1/auth/register`, `/api/v1/auth/login`, `/api/v1/auth/demo`, `/api/v1/auth/refresh`, `/api/v1/auth/logout`, and `/api/v1/auth/me`) backed by Argon2id password hashing (`pwdlib[argon2]`), short-lived JWT access tokens (15m default), SHA-256 hashed single-use rotating refresh tokens in PostgreSQL, and in-memory sliding-window rate limiters (`DEMO_RATE_LIMIT_PER_HOUR=10` req/hour/IP, `REGISTER_RATE_LIMIT_PER_HOUR=10` req/hour/IP, and `LOGIN_RATE_LIMIT_PER_MINUTE=10` req/min/IP using `JWT_SECRET_KEY` as salt and bounded to `max_keys=10_000`; up to $2\times$ burst under `max-instances=2` within FinOps limits) with a hard 1-hour session TTL (`DEMO_SESSION_TTL_MINUTES=60` canonical config source) and flag-based sample access (`is_demo = true`) for recruiter demo evaluators. The frontend (`quantis-web` on React + TypeScript + Vite + Tailwind CSS) mirrors the OpenAPI 3.1 schemas to provide 1-Click Recruiter Demo onboarding, standard registration/login forms, automatic token refresh, and explicit logout.

## Technical Context

**Language/Version**: Python 3.12 (Backend `quantis-api`), TypeScript 5.x / Node.js 20+ (Frontend `quantis-web`)

**Primary Dependencies**:
- **Backend**: FastAPI, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.0 (Async), `asyncpg`, Alembic, `pwdlib[argon2]`, `PyJWT`, `email-validator`, `httpx`
- **Frontend**: React 18+, TypeScript, Vite, Tailwind CSS, React Router

**Storage**: PostgreSQL 16+ (Neon Serverless Free Tier with SSL in production; local PostgreSQL via Docker Compose in development; zero Redis/Memorystore dependencies)

**Testing**:
- **Backend**: `pytest`, `pytest-asyncio`, `httpx` (`AsyncClient` for ASGI contract/integration tests), `ruff`, `mypy`
- **Frontend**: `vitest`, React Testing Library, `eslint`, `tsc --noEmit`

**Target Platform**: GCP Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`, `512 MiB` memory limit per container instance, Linux containers) & local Docker Compose

**Project Type**: Full-stack serverless web application monorepo (`backend/` + `frontend/` + `specs/`)

**Performance Goals**:
- 1-Click Recruiter Demo login (`POST /api/v1/auth/demo`) end-to-end transition `< 3 seconds` (SC-001), `< 250ms` p95 API latency (excluding cold start)
- Standard registration + login workflow completion `< 60 seconds` (SC-002)

**Constraints**:
- Scale-to-zero Cloud Run architecture (`min-instances=0`, `max-instances=2`) with total monthly GCP spend `< $10/month` (Free Tier target)
- **Cloud Run Concurrency, Memory Guard & DoS Timeout**: All Argon2id password operations (`create_demo_session`, `register_user`, `verify_credentials`) wrap Argon2id hashing (`memory_cost=65536` [64 MiB]) in `asyncio.Semaphore(2)` to cap concurrent hashing memory spikes at `~128 MiB` on `512 MiB` Cloud Run instances, with a `PASSWORD_OP_TIMEOUT_SECONDS=2.0` acquisition timeout returning `429 AUTH_RATE_LIMITED` (`Retry-After: 5`) if saturated
- Strictly forbidden hourly-billed idle resources: no Cloud SQL, no Memorystore (Redis), no Global HTTP Load Balancers
- Zero raw refresh tokens or plaintext passwords persisted or logged; Argon2id mandatory for passwords; SHA-256 digest storage mandatory for refresh tokens
- **Demo User Lifecycle & Database Cleanup (Neon Free Tier)**: Expired demo sessions (`is_demo = True` where `created_at + DEMO_SESSION_TTL_MINUTES < now()`) MUST NOT accumulate indefinitely in Neon PostgreSQL; post-MVP maintenance schedules an automated cleanup worker or Cloud Scheduler endpoint that purges expired demo `users` rows and cascades (`ON DELETE CASCADE`) to their `refresh_tokens`

**Scale/Scope**:
- 2 core domain entities (`User`, `RefreshToken`) + 1 initial Alembic migration
- 6 REST API endpoints under `/api/v1/auth/*` mirrored in `specs/openapi.yaml` and frontend TypeScript client types
- Rate limits of `10 demo sessions / hour / IP` (`DEMO_RATE_LIMIT_PER_HOUR=10`), `10 registrations / hour / IP` (`REGISTER_RATE_LIMIT_PER_HOUR=10`), and `10 login attempts / minute / IP` (`LOGIN_RATE_LIMIT_PER_MINUTE=10`) via serverless-instance-scoped in-memory sliding windows (`max_keys=10_000`) salted with `JWT_SECRET_KEY`, and hard `1-hour TTL` per demo user (`DEMO_SESSION_TTL_MINUTES=60` canonical config source)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked and verified after Phase 1 design.*

| Principle | Gate Requirement | Pre-Research Status | Post-Design Status | Verification Evidence |
|-----------|------------------|---------------------|--------------------|-----------------------|
| **I. Strict English Policy & Code Quality** | 100% English across specs, code, schemas, tests, and UI; Python passes `ruff` + `mypy` + Pydantic v2; Frontend passes `eslint` + `tsc --noEmit`. | PASS | PASS | All artifacts (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `openapi.yaml`, `quickstart.md`) are 100% in English; `ruff`, `mypy`, `eslint`, and `tsc --noEmit` gates defined in `quickstart.md`. |
| **II. Contract-First SDD** | Update `specs/domain.md` and `specs/openapi.yaml` as Single Source of Truth prior to writing application code. | PASS | PASS | Canonical [specs/domain.md](../../specs/domain.md), [specs/openapi.yaml](../../specs/openapi.yaml), [data-model.md](./data-model.md), and [contracts/openapi.yaml](./contracts/openapi.yaml) created and synchronized. |
| **III. Test-First (TDD Red-Green-Refactor)** | `pytest` contract and unit tests authored and verified to fail before implementing endpoints or services. | PASS | PASS | Test structure (`tests/contract/`, `tests/unit/`, `tests/integration/`) and validation workflow established prior to implementation. |
| **IV. AI Role Separation** | Antigravity Gemini owns `specs/`, DB models, IAM, and architecture; Claude Code owns terminal TDD execution and implementation. | PASS | PASS | Antigravity Gemini authored all Phase 0/Phase 1 architectural specs, domain models, and OpenAPI 3.1 contracts. |
| **V. Security by Design** | Zero hardcoded secrets (`pydantic-settings` + Secret Manager); Argon2id via `pwdlib`; 15–30m JWT access tokens + revocable hashed refresh tokens; `.pre-commit-config.yaml` with `gitleaks` & `ruff`. | PASS | PASS | `pwdlib[argon2]` selected for password hashing with `asyncio.Semaphore(2)` memory guard + `2.0s` timeout; `PyJWT` (15m) + SHA-256 hashed `RefreshToken` table designed with single-use rotation and hard 1h demo TTL. |
| **VI. GCP FinOps & Scale-to-Zero** | No Cloud SQL, Redis, or Global LB; Cloud Run `min-instances=0`, `max-instances=2`; rate limits on public Demo account. | PASS | PASS | Rate limiting on `/demo`, `/register`, and `/login` uses a serverless-instance-scoped in-memory sliding window (`max_keys=10_000`) with `JWT_SECRET_KEY`-salted SHA-256 IP hash (up to 2x burst under `max-instances=2`, zero Redis/Cloud Armor dependency). |

## Project Structure

### Documentation (this feature)

```text
specs/001-auth-and-demo-session/
├── plan.md              # This file (/speckit-plan command output)
├── research.md          # Phase 0 output (/speckit-plan command)
├── data-model.md        # Phase 1 output (/speckit-plan command)
├── quickstart.md        # Phase 1 output (/speckit-plan command)
├── contracts/
│   └── openapi.yaml     # Phase 1 OpenAPI 3.1 contract for auth endpoints
└── tasks.md             # Phase 2 output (/speckit-tasks command - NOT created by /speckit-plan)
```

### Canonical Root Specifications (synchronized in Phase 1)

```text
specs/
├── domain.md            # Canonical domain entities & business invariants (User, RefreshToken)
└── openapi.yaml         # Canonical OpenAPI 3.1 REST specification
```

### Source Code (repository root)

```text
backend/
├── alembic/
│   ├── versions/
│   │   └── 0001_create_users_and_refresh_tokens.py
│   └── env.py
├── alembic.ini
├── app/
│   ├── __init__.py
│   ├── main.py                      # FastAPI app factory, CORS, exception handlers, router mount
│   ├── core/
│   │   ├── config.py                # pydantic-settings (ENV, DATABASE_URL, JWT_SECRET_KEY, TTLs, rate limits)
│   │   ├── database.py              # SQLAlchemy 2.0 AsyncEngine & AsyncSession dependency
│   │   ├── exceptions.py            # AuthError domain exception carrying ErrorCode & status_code
│   │   ├── security.py              # Argon2id (pwdlib), PyJWT encode/decode, SHA-256 token hashing
│   │   └── rate_limit.py            # Serverless sliding-window IP rate limiters (/demo, /register, /login)
│   ├── models/
│   │   ├── __init__.py
│   │   ├── base.py                  # SQLAlchemy 2.0 DeclarativeBase & UTC timestamp mixins
│   │   ├── user.py                  # User entity (id, email, hashed_password, is_demo, timestamps)
│   │   └── refresh_token.py         # RefreshToken entity (id, user_id, token_hash, expires_at, revoked_at)
│   ├── schemas/
│   │   ├── auth.py                  # Mirrored Pydantic v2 request/response schemas & ErrorResponse
│   │   └── user.py                  # UserResponse schema (strictly excluding hashed_password)
│   ├── services/
│   │   └── auth_service.py          # Registration, login, 1-click demo provisioning, rotation, logout
│   └── api/
│       ├── deps.py                  # get_current_user dependency (validates JWT + demo 1h hard TTL)
│       └── v1/
│           ├── router.py            # API v1 router aggregator
│           └── endpoints/
│               └── auth.py          # POST /register, /login, /demo, /refresh, /logout & GET /me
├── tests/
│   ├── conftest.py                  # Async test DB fixtures & httpx AsyncClient
│   ├── contract/
│   │   └── test_auth_openapi.py     # Verifies FastAPI routes & schemas match specs/openapi.yaml
│   ├── unit/
│   │   ├── test_security.py         # Argon2id, JWT claims/TTL, SHA-256 refresh hash unit tests
│   │   └── test_auth_service.py     # Email normalization, demo 1h TTL cap, rotation, rate limit unit tests
│   └── integration/
│       └── test_auth_endpoints.py   # End-to-end HTTP tests for US1 (/demo), US2 (/register, /login), US3 (/refresh, /logout, /me)
├── Dockerfile
└── pyproject.toml                   # Python 3.12 dependencies, ruff, mypy, pytest config

frontend/
├── src/
│   ├── App.tsx                          # Root router (/login, /workspace) & DemoSessionBanner wrapper
│   ├── main.tsx                         # React DOM entry point with BrowserRouter & AuthProvider
│   ├── types/
│   │   └── auth.ts                      # TypeScript interfaces mirroring specs/openapi.yaml schemas
│   ├── services/
│   │   └── authApi.ts                   # API client for /api/v1/auth/* with automatic refresh rotation
│   ├── context/
│   │   └── AuthContext.tsx              # In-memory session state (access_token kept strictly in-memory), user profile (is_demo badge), login/demo/logout actions
│   ├── pages/
│   │   ├── LoginPage.tsx                # Standard login + prominent 1-Click Recruiter Demo button
│   │   ├── RegisterPage.tsx             # Standard analyst registration form with validation feedback
│   │   └── WorkspacePage.tsx            # Preloaded sample audit workspace placeholder for post-demo/login redirects
│   └── components/
│       └── DemoSessionBanner.tsx        # Displays active Demo Session status & remaining 1-hour TTL
├── tests/
│   └── AuthFlow.test.tsx                # Component tests for 1-Click Demo, Login, and Registration
├── Dockerfile
├── package.json
└── tsconfig.json
```

**Structure Decision**: Adopted the canonical Quantis Cloud monorepo structure (`specs/`, `backend/`, `frontend/`) mandated by the Constitution (`Monorepo Structure & Operational Workflow`). All backend authentication models, schemas, services, and endpoints are modularized under `backend/app/` with mirrored `contract/`, `unit/`, and `integration/` test suites under `backend/tests/` and frontend TypeScript modules under `frontend/src/` (including `App.tsx` routing and `WorkspacePage.tsx` for post-demo login redirects, keeping `access_token` strictly in-memory inside `AuthContext`).

## Complexity Tracking, Architectural Determinations & Scheduled Maintenance

> **No Constitution Check violations occurred.** All design choices strictly adhere to the 6 core principles and FinOps guardrails.

| Area | Current Implementation (Feature 001) | Architectural Determination & Risk | Planned Remediation / Post-MVP Follow-Up |
|------|--------------------------------------|------------------------------------|------------------------------------------|
| **1. Cloud Run Concurrency, Memory Guard & DoS Timeout (`backend/app/services/auth_service.py`)** | `asyncio.Semaphore(2)` wraps all Argon2id password operations (`memory_cost=65536` [64 MiB]) across `/demo`, `/register`, and `/login` with a `2.0s` acquisition timeout (`PASSWORD_OP_TIMEOUT_SECONDS`). | Unbounded concurrent Argon2id calls on a `512 MiB` Cloud Run container instance could spike memory usage and risk container OOM termination, while an unbounded wait queue could starve `/demo`. | Enforced `asyncio.Semaphore(2)` concurrency limit (`~128 MiB` peak) paired with `asyncio.timeout(2.0)` failing fast with `429 AUTH_RATE_LIMITED` (`Retry-After: 5`). |
| **2. Demo User Lifecycle & Database Cleanup (`users` / `refresh_tokens` on Neon Free Tier)** | Expired demo sessions (`is_demo = True` where `created_at + DEMO_SESSION_TTL_MINUTES < now()`) are rejected at authentication/refresh time (`401 AUTH_DEMO_SESSION_EXPIRED`), but expired rows remain in PostgreSQL. | Expired demo `users` and `refresh_tokens` rows must not accumulate indefinitely in Neon Serverless Free Tier (`0.5 GB` storage ceiling). | **Scheduled Post-MVP Maintenance Task**: Implement an automated cleanup worker or OIDC-authenticated Cloud Scheduler endpoint (`DELETE FROM users WHERE is_demo = TRUE AND created_at + make_interval(mins => DEMO_SESSION_TTL_MINUTES) < now()`) that purges expired demo users and cascades (`ON DELETE CASCADE`) to their `refresh_tokens`. |
| **3. Cloud Run Ingress & `X-Forwarded-For` Rate Limiting (`backend/app/core/rate_limit.py`)** | In-memory per-instance sliding windows (`DEMO_RATE_LIMIT_PER_HOUR=10`, `REGISTER_RATE_LIMIT_PER_HOUR=10`, `LOGIN_RATE_LIMIT_PER_MINUTE=10`, `max_keys=10_000`) keyed by SHA-256 hashed IP (`X-Forwarded-For` / `request.client.host`). | GCP Cloud Run (Google Front End / GFE) strictly injects and appends the true client IP to `X-Forwarded-For` on ingress. Rate limiting remains serverless-instance-scoped (`max-instances=2`) without Redis. | Reaffirmed serverless-instance-scoped in-memory rate limiting as acceptable for MVP and 100% compliant with Constitutional FinOps rules (Principle VI — zero Redis/Memorystore), with `max_keys=10_000` oldest-key eviction to bound memory. |
