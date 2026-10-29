# Quantis Cloud (`quantis-cloud`) — Antigravity Gemini Context & Operational Guide

**Status**: Active | **Methodology**: Spec-Driven Development (SDD) & Strict Red-Green-Refactor TDD  
**Constitution Version**: `1.0.0` ([`.specify/memory/constitution.md`](.specify/memory/constitution.md))  
**Active Feature**: `001-auth-and-demo-session` ([`specs/001-auth-and-demo-session/`](specs/001-auth-and-demo-session/))

---

## 1. Vision & Architectural Overview

**Quantis Cloud** is a serverless SaaS platform on Google Cloud Platform (GCP) for deterministic statistical spreadsheet auditing and AI-assisted executive financial reporting.

### Core Technology Stack & Service Boundaries

| Layer | Technology Stack | Architectural Responsibility |
| :--- | :--- | :--- |
| **Backend & API (`quantis-api`)** | Python 3.12, FastAPI, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.0 (Async + `asyncpg`), Alembic, `pwdlib[argon2]`, `PyJWT`, `httpx` | Stateless REST API on GCP Cloud Run handling JWT authentication, single-use refresh token rotation, 1-Click Recruiter Demo provisioning, GCS Signed URLs v4, OIDC worker endpoints, and outbound webhooks. |
| **Analytical Engine** | Pandas, NumPy, OpenPyXL | 100% deterministic math to detect duplicates, missing values, formula injection, and statistical outliers ($Z\text{-Score} > 3.0$ / IQR), generating highlighted Excel reports. |
| **AI Advisor** | Google Vertex AI (Gemini 2.5 Flash via `google-genai` SDK) | Authenticates via GCP IAM Service Accounts; uses Pydantic Structured Outputs to translate deterministic Pandas metrics into executive summaries (never performs raw math in the LLM). |
| **Frontend (`quantis-web`)** | React 18+, TypeScript 5.x, Vite, Tailwind CSS, React Router, Vitest | Multi-stage Docker SPA (Node build -> Nginx Alpine) on Cloud Run featuring prominent 1-Click Recruiter Demo onboarding, direct GCS uploads, and audit dashboards. |
| **Database** | PostgreSQL 16+ | Neon Serverless Free Tier (SSL) in production; local PostgreSQL 16 via Docker Compose in development. |
| **Cloud & Async Infrastructure** | GCP Cloud Run, Cloud Storage (GCS), Cloud Tasks, Secret Manager | `ENV=local`: `/tmp/uploads` + FastAPI `BackgroundTasks`. `ENV=production`: GCS Signed URLs v4 (`PUT`) + Cloud Tasks with OIDC authentication. |

---

## 2. Non-Negotiable Constitutional Principles

All specifications, architectural plans, and code contributions MUST strictly adhere to [`.specify/memory/constitution.md`](.specify/memory/constitution.md):

1. **Strict English Policy & Code Quality (Principle I)**:
   - 100% of repository artifacts (code, identifiers, DB schemas, OpenAPI specs, commit messages, comments, tests, UI text, and documentation) MUST be written in English.
   -Note: [`.agents/rules`](.agents/rules) and [`.gitignore`](.gitignore) currently contain Portuguese comments that should be normalized to English when touched.
   - **Backend Gates**: `ruff check .`, `ruff format --check .`, `mypy app tests`, and strict Pydantic v2 (`.model_dump()`, never deprecated v1 `.dict()`).
   - **Frontend Gates**: `npm run lint` (`eslint`) and `npx tsc --noEmit`.
2. **Contract-First Spec-Driven Development (Principle II)**:
   - No application code may be written before updating the Single Source of Truth in [`specs/domain.md`](specs/domain.md) and [`specs/openapi.yaml`](specs/openapi.yaml).
   - FastAPI Pydantic schemas and Frontend TypeScript interfaces MUST mirror [`specs/openapi.yaml`](specs/openapi.yaml) 1:1.
3. **Test-First Red-Green-Refactor TDD (Principle III — NON-NEGOTIABLE)**:
   - Contract, unit, and integration tests (`pytest` / `vitest`) MUST be written and verified to fail (**Red**) before implementing business or endpoint logic (**Green**), followed by cleanup (**Refactor**).
4. **AI Role Separation & Execution Boundaries (Principle IV)**:
   - **Antigravity Gemini (`agy` - Architect & Planner)**: Operates with **GitHub Spec Kit** (`.specify/`). Exclusively owns specifications (`specs/`), data domain models (`specs/domain.md`), OpenAPI schemas (`specs/openapi.yaml`), task generation (`tasks.md`), GCP IAM/infrastructure policies, and architectural/contract audit reviews. Never writes application code in `backend/` or `frontend/`.
   - **Claude Code (`claude` - Builder & Executor)**: Operates with the **Superpowers framework** following strict Red-Green-Refactor TDD. Consumes specs in read-only mode from `specs/` and `.specify/`. Exclusively owns terminal workflows, test implementations (`tests/`), FastAPI/React business logic, and code review/quality verification passes. Never modifies specifications or constitutional files directly.
5. **Security by Design (Principle V — NON-NEGOTIABLE)**:
   - **Zero Hardcoded Secrets**: Local `.env` is git-ignored; `.env.example` is versioned; production secrets are injected from GCP Secret Manager via `pydantic-settings`.
   - **Authentication & Cryptography**: Passwords hashed exclusively with Argon2id (`pwdlib[argon2]`, `time_cost=3`, `memory_cost=65536`, `parallelism=4`). Short-lived `HS256` JWT access tokens (15m default) paired with opaque 384-bit refresh tokens (`secrets.token_urlsafe(48)`) persisted only as SHA-256 hex digests (`token_hash`) with single-use rotation (`revoked_at`).
   - **Spreadsheet Hardening**: Direct-to-GCS uploads via Signed URLs v4, magic byte header verification, CSV/XLSX formula injection neutralization (`=`, `+`, `-`, `@`), and strict file size/row limits.
   - **Git Hooks**: Pre-commit hooks running `gitleaks` and `ruff`.
6. **GCP FinOps & Scale-to-Zero Guardrails (Principle VI)**:
   - Total cloud expenditure MUST remain under **$10/month** (targeting GCP Free Tier), backed by a $5.00 GCP Billing Budget Alert.
   - **Strictly Forbidden Resources**: Cloud SQL, Memorystore (Redis), Global HTTP Load Balancers, and Cloud Armor.
   - **Compute & Lifecycle**: Cloud Run in `us-central1` with `min-instances=0` and `max-instances=2`; 30-day GCS auto-deletion lifecycle; Artifact Registry cleanup keeping only the last 2 images; serverless-compatible rate limiting on public Demo endpoints.

---

## 3. Canonical Monorepo Structure

```text
quantis-cloud/
├── GEMINI.md                  # Antigravity Gemini architectural context & memory (this file)
├── CLAUDE.md                  # Claude Code execution protocol, contract digest & build state
├── .claude/
│   └── skills/                # Spec Kit agent skills configured for Claude Code
├── .agents/
│   ├── rules                  # Context7 MCP lookup enforcement rules
│   └── skills/                # Spec Kit & custom architectural skills (data-model-architect, gcp-infra-iam-spec, security-audit-reviewer, spec-feature-architect, spec-verifier, vertex-prompt-engineer)
├── .specify/                  # Spec Kit configuration, scripts, templates, and constitution.md
├── specs/                     # Single Source of Truth
│   ├── domain.md              # Canonical domain entities & invariants (User, RefreshToken, etc.)
│   ├── openapi.yaml           # Canonical OpenAPI 3.1 REST contract
│   └── 001-auth-and-demo-session/
│       ├── spec.md            # Feature 001 requirements, user stories, & clarifications
│       ├── plan.md            # Technical architecture, structure, & Constitution check
│       ├── research.md        # Phase 0 architectural & security decisions
│       ├── data-model.md      # ERD, table definitions, state machines, & validation rules
│       ├── quickstart.md      # Local setup, test commands, & E2E curl validation scenarios
│       ├── tasks.md           # 51 dependency-ordered TDD implementation tasks (T001–T051)
│       ├── checklists/
│       │   └── requirements.md
│       └── contracts/
│           └── openapi.yaml   # Feature 001 OpenAPI 3.1 contract (mirrored in specs/openapi.yaml)
├── backend/                   # FastAPI + SQLAlchemy 2.0 + Alembic + Pytest (Phases 1–3 complete)
├── frontend/                  # React + TypeScript + Vite + Tailwind (Phases 1–3 complete)
├── sample_data/               # (Planned) Datasets with intentional anomalies for demo/tests
├── .env.example               # Environment variables template
├── .pre-commit-config.yaml    # Gitleaks & Ruff hooks
└── docker-compose.yml         # Local stack (API + Web + Local Postgres 16)
```

---

## 4. Current Project State & Progress Summary

### Completed Milestones (Spec Kit Design & Implementation Phases 1–4 for Feature `001-auth-and-demo-session`)
- **Git Repository & Dual-Agent Tooling Initialized**:
  - Git repository initialized on `main` tracking governance, specifications, and multi-agent configuration.
  - Spec Kit (`v1.2.3`) initialized for both Antigravity (`agy`) under [`.agents/skills/`](.agents/skills/) and Claude Code (`claude`) under [`.claude/skills/`](.claude/skills/), with PowerShell helper scripts in [`.specify/scripts/powershell/`](.specify/scripts/powershell/).
  - Custom Antigravity architectural & review skills provisioned in [`.agents/skills/`](.agents/skills/): `data-model-architect`, `gcp-infra-iam-spec`, `security-audit-reviewer`, `spec-feature-architect`, `spec-verifier`, and `vertex-prompt-engineer`.
  - Builder execution protocol established in [`CLAUDE.md`](CLAUDE.md), documenting role boundaries, contract digests, and pre-implementation environment checks.
  - Project Constitution (`v1.0.0`) ratified in [`.specify/memory/constitution.md`](.specify/memory/constitution.md).
- **Canonical Root Contracts Synchronized**:
  - [`specs/domain.md`](specs/domain.md): Defines `User` (`users`) and `RefreshToken` (`refresh_tokens`) entities, field constraints, email normalization rules, Argon2id hashing invariants, single-use refresh token rotation, and 1-Click Recruiter Demo 1-hour hard TTL and isolation rules. Reserves `AuditJob`, `Anomaly`, and `WebhookLog` for subsequent features.
  - [`specs/openapi.yaml`](specs/openapi.yaml): Defines OpenAPI 3.1 contract for all 6 authentication endpoints (`POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/demo`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`) and standardized `ErrorResponse` codes (`AUTH_EMAIL_ALREADY_EXISTS`, `AUTH_INVALID_CREDENTIALS`, `AUTH_TOKEN_INVALID`, `AUTH_TOKEN_EXPIRED`, `AUTH_TOKEN_REVOKED`, `AUTH_DEMO_SESSION_EXPIRED`, `AUTH_DEMO_RATE_LIMITED`, `AUTH_RATE_LIMITED`, `VALIDATION_ERROR`).
- **Feature `001-auth-and-demo-session` Design Artifacts**:
  - [`spec.md`](specs/001-auth-and-demo-session/spec.md) & [`checklists/requirements.md`](specs/001-auth-and-demo-session/checklists/requirements.md): All 3 user stories (`US1`: 1-Click Recruiter Demo Login [P1 MVP], `US2`: Standard User Registration & Login [P2], `US3`: Seamless Session Renewal & Secure Logout [P3]), edge cases, functional requirements (`FR-001`–`FR-011`), measurable outcomes (`SC-001`–`SC-005`), and clarifications completed and validated.
  - [`research.md`](specs/001-auth-and-demo-session/research.md) & [`plan.md`](specs/001-auth-and-demo-session/plan.md): Finalized decisions on `pwdlib[argon2]` (with `asyncio.Semaphore(2)` memory guard + `2.0s` acquisition timeout for 512 MiB Cloud Run instances), `PyJWT` (`HS256`, 15m TTL), SHA-256 hashed refresh tokens in JSON payloads, serverless instance-scoped sliding-window IP rate limiting (`max_keys=10_000` on `/demo` [10/hr/IP], `/register` [10/hr/IP], and `/login` [10/min/IP] using SHA-256 hashed IP behind Cloud Run GFE `X-Forwarded-For`), flag-based sample unlocking (`is_demo = true`), and post-MVP Neon Free Tier expired demo user cleanup.
  - [`data-model.md`](specs/001-auth-and-demo-session/data-model.md) & [`quickstart.md`](specs/001-auth-and-demo-session/quickstart.md): Complete ER diagrams, state transitions, Pydantic v2 validation rules, and local test/verification commands.
  - [`tasks.md`](specs/001-auth-and-demo-session/tasks.md): 53 actionable, dependency-ordered tasks (`T001`–`T051` + `T039a`–`T039b` Post-Phase 4 Hardening) organized across 6 phases.
- **Completed Implementation Phases (`39 / 53` tasks completed)**:
  - **Phase 1: Setup (`T001`–`T006` — Complete)**: Monorepo scaffolding (`backend/`, `frontend/`), `.env.example`, `docker-compose.yml`, Dockerfiles, and `.pre-commit-config.yaml`.
  - **Phase 2: Foundational (`T007`–`T020` — Complete)**: `config.py`, `database.py`, `User` & `RefreshToken` SQLAlchemy 2.0 models, Alembic migration `0001`, `security.py` + unit tests, base Pydantic v2 schemas, `get_current_user` dependency, FastAPI app factory, `conftest.py`, and frontend `auth.ts` types.
  - **Phase 3: User Story 1 — 1-Click Recruiter Demo Login (`T021`–`T030`, P1 MVP — Complete & Signed Off)**: Contract, unit, and integration tests (`T021`–`T023`), sliding-window rate limiter (`T024`), `create_demo_session` (`T025`), `/demo` and `/me` endpoints (`T026`), and frontend Demo UI & tests (`T027`–`T030`).
  - **Phase 4: User Story 2 — Standard Registration & Login (`T031`–`T039`, P2 — Complete)**: Contract, unit, and integration tests (`T031`–`T033`), `UserRegisterRequest` & `UserLoginRequest` schemas (`T034`), `register_user` & `authenticate_user` (`T035`), `/register` & `/login` endpoints (`T036`), and frontend Register/Login UI & tests (`T037`–`T039`).

### Active & Pending Work (Post-Phase 4 Hardening & Phases 5–6)
- **Post-Phase 4 Hardening (`T039a`–`T039b` — Next Up)**:
  - `T039a` (Red): Failing unit, contract, and integration tests for `/register` (`10/hr/IP`) and `/login` (`10/min/IP`) rate limiting (`429 AUTH_RATE_LIMITED`), `SlidingWindowRateLimiter` `max_keys=10_000` eviction, `_run_password_op` `2.0s` semaphore timeout (`429 AUTH_RATE_LIMITED`, `Retry-After: 5`), `UserLoginRequest.email` schema parity (`pattern: '^[^@\s]{1,64}@[^@\s]+$'`, no `format: email`), and sanitized `422` password error messages.
  - `T039b` (Green/Refactor): Implement `AUTH_RATE_LIMITED`, rate limiters on `/register` and `/login`, semaphore timeout, `LoginEmail` pattern schema, and `string_pattern_mismatch` sanitization in `summarize_validation_errors`.
- **Phase 5: User Story 3 — Session Renewal & Logout (`T040`–`T047`, P3)**: Red-phase tests (`T040`–`T042`) -> `RefreshRequest`/`LogoutRequest` schemas (`T043`) -> `refresh_session` & `logout_session` (`T044`) -> `/refresh` and `/logout` endpoints (`T045`) -> frontend 401 refresh interceptor & logout (`T046`–`T047`).
- **Phase 6: Polish & Verification (`T048`–`T051`)**: Full OpenAPI parity check, `ruff`, `mypy`, `eslint`, `tsc --noEmit`, `pytest`, and `vitest` gates.

---

## 5. Operational Guidelines for Future Sessions

1. **Mandatory Context7 Documentation Lookup ([`.agents/rules`](.agents/rules))**:
   - Whenever implementing or refactoring code involving **FastAPI**, **Pydantic v2**, **SQLAlchemy 2.0** (2.0 syntax, `select()`, `AsyncSession`, `Mapped`), **React / TypeScript / Tailwind CSS**, or **Google Cloud Run / Cloud Storage**, ALWAYS query the **Context7 MCP server** (`resolve-library-id` -> `query-docs`) first to verify up-to-date syntax and avoid deprecated patterns.
2. **Spec Kit Workflow Discipline**:
   - Use the Spec Kit skills (`speckit-specify`, `speckit-clarify`, `speckit-plan`, `speckit-tasks`, `speckit-analyze`, `speckit-implement`, `speckit-converge`, `speckit-checklist`) to manage feature lifecycles.
   - Before writing or modifying any application code, verify that [`specs/domain.md`](specs/domain.md) and [`specs/openapi.yaml`](specs/openapi.yaml) reflect the target behavior.
3. **Strict Red-Green-Refactor Execution**:
   - Never implement a service method or API endpoint before its corresponding contract, unit, and integration tests are written and confirmed to fail.
   - Mark tasks `[x]` in [`specs/001-auth-and-demo-session/tasks.md`](specs/001-auth-and-demo-session/tasks.md) immediately as each task is completed and verified.
4. **Quality & Security Verification Commands**:
   - **Backend**:
     ```powershell
     cd backend
     pytest -v
     ruff check .
     ruff format --check .
     mypy app tests
     ```
   - **Frontend**:
     ```powershell
     cd frontend
     npm run lint
     npx tsc --noEmit
     npx vitest run
     ```
5. **Language Policy Maintenance**:
   - Keep all new and modified files 100% in English per Constitution Principle I.
