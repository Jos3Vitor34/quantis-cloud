# Quantis Cloud (`quantis-cloud`) — Antigravity Gemini Context & Operational Guide

**Status**: Active | **Methodology**: Spec-Driven Development (SDD) & Strict Red-Green-Refactor TDD  
**Constitution Version**: `1.0.0` ([`.specify/memory/constitution.md`](.specify/memory/constitution.md))  
**Active Feature**: `002-spreadsheet-audit-engine` ([`specs/002-spreadsheet-audit-engine/`](specs/002-spreadsheet-audit-engine/), branch `feat/002-spreadsheet-ingestion`)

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
   - Note: [`.agents/rules`](.agents/rules) and [`.gitignore`](.gitignore) currently contain Portuguese comments that should be normalized to English when touched.
   - **Backend Gates**: `ruff check .`, `ruff format --check .`, `mypy app tests`, and strict Pydantic v2 (`.model_dump()`, never deprecated v1 `.dict()`).
   - **Frontend Gates**: `npm run lint` (`eslint`) and `npx tsc --noEmit`.
2. **Contract-First Spec-Driven Development (Principle II)**:
   - No application code may be written before updating the Single Source of Truth in [`specs/domain.md`](specs/domain.md) and [`specs/openapi.yaml`](specs/openapi.yaml).
   - FastAPI Pydantic schemas and Frontend TypeScript interfaces MUST mirror [`specs/openapi.yaml`](specs/openapi.yaml) 1:1.
3. **Test-First Red-Green-Refactor TDD (Principle III — NON-NEGOTIABLE)**:
   - Contract, unit, and integration tests (`pytest` / `vitest`) MUST be written and verified to fail (**Red**) before implementing business or endpoint logic (**Green**), followed by cleanup (**Refactor**).
4. **AI Role Separation & Execution Boundaries (Principle IV)**:
   - **Antigravity Gemini (`agy` Architect & Planner)**: Operates with **GitHub Spec Kit** (`.specify/`) and leverages configured **Global Agent Skills** (`~/.gemini/antigravity-cli/skills/`). Exclusively owns specifications (`specs/`), data domain models (`specs/domain.md`), OpenAPI schemas (`specs/openapi.yaml`), task generation (`tasks.md`), GCP IAM/infrastructure policies, and architectural/contract audit reviews. Never writes application code in `backend/` or `frontend/`.
   - **Claude Code (`claude` Builder & Executor)**: Operates with the **Superpowers framework** following strict Red-Green-Refactor TDD. Consumes specs in read-only mode from `specs/` and `.specify/`. Exclusively owns terminal workflows, test implementations (`tests/`), FastAPI/React business logic, and code review/quality verification passes. Never modifies specifications or constitutional files directly.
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

## 3. Global Agent Skills & Tooling Infrastructure

Antigravity operates with centralized **Global Skills** installed at `~/.gemini/antigravity-cli/skills/` (and mirrored in `~/.gemini/config/skills/`). Gemini MUST proactively invoke or reference these standardized skills for specialized architectural design, security audits, and code verification:

| Skill Identifier | Scope / Directory | Primary Responsibility & Trigger Scenarios |
| :--- | :--- | :--- |
| **`fastapi-async-review`** | Global (`~/.gemini/antigravity-cli/skills/fastapi-async-review/`) | Dedicated FastAPI, SQLAlchemy 2.0 Async, and Pydantic v2 review. Enforces non-blocking event loop discipline, prevents `MissingGreenlet` via eager loading (`selectinload`/`joinedload`), and validates `model_config = ConfigDict(from_attributes=True)`. |
| **`security-audit`** / **`security-audit-reviewer`** | Global (`~/.gemini/antigravity-cli/skills/security-audit/`) | Deep OWASP API Top 10 auditing, taint analysis, secret detection, broken object level authorization (BOLA/IDOR), and tenant boundary isolation. |
| **`code-review`** | Global (`~/.gemini/antigravity-cli/skills/code-review/`) | General pull request and `git diff` review. Categorizes findings into `[BLOCKER]`, `[WARNING]`, and `[NIT]` with concrete replacement code blocks. |
| **`data-model-architect`** | Global (`~/.gemini/antigravity-cli/skills/data-model-architect/`) | Relational domain modeling, PostgreSQL index strategies, Alembic migration compatibility, and state transition validation. |
| **`gcp-infra-iam-spec`** | Global (`~/.gemini/antigravity-cli/skills/gcp-infra-iam-spec/`) | Least-privilege IAM binding specs, Cloud Run service account permissions, GCS signed URL v4 policies, and GCP FinOps compliance. |
| **`spec-feature-architect`** | Global (`~/.gemini/antigravity-cli/skills/spec-feature-architect/`) | Spec-Driven Development (SDD) orchestration. Drafts and refines `spec.md`, `plan.md`, `research.md`, and `data-model.md` before executor handoff. |
| **`vertex-prompt-engineer`** | Global (`~/.gemini/antigravity-cli/skills/vertex-prompt-engineer/`) | Designs deterministic Vertex AI system prompts, few-shot examples, and Pydantic Structured Output schemas for the AI Advisor layer. |

> **Note on Project Skills**: The workspace directory `.agents/skills/` may hold project-specific Spec Kit workflows (e.g., `speckit-*`, `spec-verifier`), while reusable cross-cutting skills are executed globally.

---

## 4. Canonical Monorepo Structure

```text
quantis-cloud/
├── GEMINI.md                  # Antigravity Gemini architectural context & memory (this file)
├── CLAUDE.md                  # Claude Code execution protocol, contract digest & build state
├── .claude/
│   └── skills/                # Spec Kit agent skills configured for Claude Code
├── .agents/
│   ├── rules                  # Context7 MCP lookup enforcement rules
│   └── skills/                # Project-specific Spec Kit & workflow skills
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
│       ├── tasks.md           # 53 dependency-ordered TDD implementation tasks (T001–T051 + T039a–b)
│       ├── checklists/
│       │   └── requirements.md
│       └── contracts/
│           └── openapi.yaml   # Feature 001 OpenAPI 3.1 contract (mirrored in specs/openapi.yaml)
├── backend/                   # FastAPI + SQLAlchemy 2.0 + Alembic + Pytest (Phases 1–4 complete)
├── frontend/                  # React + TypeScript + Vite + Tailwind (Phases 1–4 complete)
├── sample_data/               # (Planned) Datasets with intentional anomalies for demo/tests
├── .env.example               # Environment variables template
├── .pre-commit-config.yaml    # Gitleaks & Ruff hooks
└── docker-compose.yml         # Local stack (API + Web + Local Postgres 16)
```

---

## 5. Current Project State & Progress Summary

### Completed Milestones (Spec Kit Design & Implementation Phases 1–4 for Feature `001-auth-and-demo-session`)
- **Git Repository & Dual-Agent Tooling Initialized**:
  - Git repository initialized on `main` tracking governance, specifications, and multi-agent configuration.
  - Spec Kit (`v1.2.3`) initialized for both Antigravity (`agy`) under [`.agents/skills/`](.agents/skills/) and Claude Code (`claude`) under [`.claude/skills/`](.claude/skills/), with PowerShell helper scripts in [`.specify/scripts/powershell/`](.specify/scripts/powershell/).
  - Centralized skills promoted to **Global Skills** under `~/.gemini/antigravity-cli/skills/` (`fastapi-async-review`, `security-audit`, `code-review`, `data-model-architect`, `gcp-infra-iam-spec`, `spec-feature-architect`, `vertex-prompt-engineer`).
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
- **Completed Implementation Phases (`49 / 53` tasks completed)**:
  - **Phase 1: Setup (`T001`–`T006` — Complete)**: Monorepo scaffolding (`backend/`, `frontend/`), `.env.example`, `docker-compose.yml`, Dockerfiles, and `.pre-commit-config.yaml`.
  - **Phase 2: Foundational (`T007`–`T020` — Complete)**: `config.py`, `database.py`, `User` & `RefreshToken` SQLAlchemy 2.0 models, Alembic migration `0001`, `security.py` + unit tests, base Pydantic v2 schemas, `get_current_user` dependency, FastAPI app factory, `conftest.py`, and frontend `auth.ts` types.
  - **Phase 3: User Story 1 — 1-Click Recruiter Demo Login (`T021`–`T030`, P1 MVP — Complete & Signed Off)**: Contract, unit, and integration tests (`T021`–`T023`), sliding-window rate limiter (`T024`), `create_demo_session` (`T025`), `/demo` and `/me` endpoints (`T026`), and frontend Demo UI & tests (`T027`–`T030`).
  - **Phase 4: User Story 2 — Standard Registration & Login (`T031`–`T039`, P2 — Complete)**: Contract, unit, and integration tests (`T031`–`T033`), `UserRegisterRequest` & `UserLoginRequest` schemas (`T034`), `register_user` & `authenticate_user` (`T035`), `/register` & `/login` endpoints (`T036`), and frontend Register/Login UI & tests (`T037`–`T039`).

  - **Post-Phase 4 Hardening (`T039a`–`T039b` — Complete)**: Rate limits on `/register` (`10/hr/IP`) and `/login` (`10/min/IP`) (`429 AUTH_RATE_LIMITED`), `SlidingWindowRateLimiter` `max_keys=10_000` eviction, `_run_password_op` `2.0s` semaphore timeout (`429 AUTH_RATE_LIMITED`, `Retry-After: 5`), `UserLoginRequest.email` schema parity (`pattern: '^[^@\s]{1,64}@[^@\s]+$'`, no `format: email`), and sanitized `422` password error messages (`string_pattern_mismatch` in `summarize_validation_errors`).
  - **Phase 5: User Story 3 — Session Renewal & Logout (`T040`–`T047`, P3 — Complete)**:
    - Backend (`T040`–`T045`): `RefreshRequest`/`LogoutRequest` (`refresh_token` 16–256 chars) in `schemas/auth.py`; `refresh_session` and `logout_session` in `auth_service.py`; `POST /auth/refresh` and `POST /auth/logout` (no access token required, body-only). The token row is read with `SELECT ... FOR UPDATE` (`populate_existing`), so concurrent presentations of one refresh token queue on the row lock: the first rotates it (old row `revoked_at` set, new row inserted, one transaction) and every other caller reads the committed `revoked_at` and gets `401 AUTH_TOKEN_REVOKED` (CWE-613 replay window closed; verified with 2- and 8-way concurrent tests on separate connections and against live `uvicorn`). Check order: unknown (`AUTH_TOKEN_INVALID`) -> revoked (`AUTH_TOKEN_REVOKED`) -> demo hour over (`AUTH_DEMO_SESSION_EXPIRED`) -> row expired (`AUTH_TOKEN_EXPIRED`). Demo refreshes reuse `demo_access_lifetime`/`new_demo_refresh_token` clamps. `issue_token_pair` now backs `authenticate_user` and `refresh_session`.
    - **Decision on a gap in the spec**: `logout` of an already-revoked token returns `200` and keeps the original `revoked_at` (idempotent); only an unrecognized token is `401 AUTH_TOKEN_INVALID`. Failed refreshes never mutate the token row. `/refresh` and `/logout` are not rate limited (not in the spec).
    - Frontend (`T046`–`T047`): `refreshSession`/`logoutSession` in `authApi.ts`; `AuthContext` replaces `endSession` with `signOut()` and adds `authorizedRequest(call)`: on a `401` (except `AUTH_DEMO_SESSION_EXPIRED`, which ends the session) it renews once and retries once. Concurrent `401`s share one in-flight renewal (refresh tokens are single use); a refused renewal (`401`) ends the session, an unreachable server keeps it. `signOut()` waits for an in-flight renewal, calls `POST /logout` with the newest refresh token, then clears state even if the call fails. `WorkspacePage` shows "Signing out…"/"Ending demo session…" while pending.

### Active & Pending Work (Feature `002-spreadsheet-audit-engine`)
- **Feature `001-auth-and-demo-session` (`T001`–`T051` + `T039a`–`T039b`)**: 100% Complete & Signed Off (53/53 tasks).
- **Feature `002-spreadsheet-audit-engine` Completed Phases (`31 / 47` tasks completed)**:
  - **Phase 1: Setup (`T001`–`T004` — Complete)**: Added `pandas`, `numpy`, `openpyxl`, `python-multipart`, `.env.example` audit defaults, `sample_data/demo_ledger_anomalies.csv`, and `/tmp/uploads` Docker configuration.
  - **Phase 2: Foundational (`T005`–`T012` — Complete & Signed Off)**: Extended `Settings` (`backend/app/core/config.py`) with audit settings and demo-vs-standard cap validators, extended `ErrorCode` (`AUDIT_*`) and scoped `test_auth_openapi.py` to the `/api/v1/auth/*` slice, implemented `AuditJob` and `Anomaly` SQLAlchemy 2.0 models and Alembic migration `0002`, created 1:1 Pydantic v2 audit schemas (`backend/app/schemas/audit.py`), implemented `LocalStorageProvider` and `GCSStorageProvider` hook (`backend/app/services/storage_service.py`), and mirrored TypeScript interfaces in `frontend/src/types/audit.ts`.
  - **Phase 3: User Story 1 — Tiered Spreadsheet Ingestion & Structural Validation (`T013`–`T022` + `T022a`–`T022b` — Complete & Signed Off)**: Implemented contract/unit/integration tests (`T013`–`T015`), `file_validator.py` (`T016`) with off-loop magic-byte/ZIP-bomb inspection and $O(N)$ case-preserving header deduplication, `UploadBodySizeGuard` (`upload_guard.py`) pre-auth streaming cap (`25 MB + 64 KiB`), `enforce_audit_upload_rate_limit` (`T017`, `20/hr/IP`), `create_audit_job` (`T018`) with orphan file cleanup on DB commit failure, `POST /api/v1/audits` (`T019`), `uploadAuditSpreadsheet` + `AuditUploadForm` (`T020`–`T022`), and Post-Phase 3 architectural sync (`T022a`–`T022b`).
  - **Phase 4: User Story 2 — Deterministic Statistical Auditing Engine (`T023`–`T029` — Implemented)**: Implemented `statistical_engine.py` (`T025`–`T027`: `ColumnProfile`, closed-form $df = 8$ Benford's Law, Tukey's IQR, MAD Modified Z-Score with $\text{MAD} = 0$ standard Z fallback, Exact & Partial Duplicates, and streamed `heapq.nsmallest` 1,000-row anomaly cap), `process_audit_job(job_id)` (`T028`), and `BackgroundTasks` dispatch (`T029`) (811 backend tests passing; 10k rows in 0.5s, 100k × 25 in 8.2s).
  - **Post-Phase 4 Architectural Rulings Synchronized in `specs/` (`T029a`–`T029b`)**:
    1. **Tiered Maximum Column Count Guardrail**: Enforce `MAX_COLUMNS_STANDARD = 100` and `MAX_COLUMNS_DEMO = 50` in `Settings` (with `MAX_COLUMNS_DEMO <= MAX_COLUMNS_STANDARD` validator) and during `_collect` in `statistical_engine.py` (failing immediately before row padding/profiling with `"Spreadsheet exceeds the maximum allowed column limit of {max_columns:,} columns for standard accounts."` / `"demo sessions."`).
    2. **Temporal Exclusion in Inferred Partial-Duplicate Keys**: Exclude columns whose header tokens intersect `TEMPORAL_TOKENS = {"date", "time", "dt", "created", "updated", "timestamp", "posted", "due", "period", "year", "month", "day"}` or whose `inferred_type` is `DATETIME`, `BOOLEAN`, or `EMPTY` from `_resolve_key_columns` heuristic fallback (`sample_data/demo_ledger_anomalies.csv` infers `["invoice_id", "vendor_code"]`).
    3. **Benford's Law Sequential & Identifier Suppression**: Suppress Benford eligibility (`eligible = False`, `status = "INSUFFICIENT_SAMPLE_SIZE"`, `chi_square = None`, `p_value = None`, `conforms = None`) when a numeric column's header tokens match `IDENTIFIER_TOKENS` or `TEMPORAL_TOKENS`, or when positive values form an arithmetic sequence.
    4. **XLSX Benign Formulas vs. Formula Injection**: Distinguish standard computational `.xlsx` formulas (`=SUM(...)`, `=A2*B2`) from dangerous external/command injection vectors (DDE `|`/`!`, `cmd`/`powershell`, `WEBSERVICE`, `FILTERXML`, `HYPERLINK`, `CALL`, `REGISTER.ID`, `RTD`, `EXEC`, `SYSTEM`, `SHELL`, or external URIs/workbook paths), evaluating cached `data_only=True` scalar values for benign `.xlsx` formulas while keeping all `.csv` formula strings flagged as `CRITICAL` `FORMULA_INJECTION`.
    5. **Cloud Run 512 MiB Memory Budget (`AUDIT_WORKER_CONCURRENCY = 1`)**: Set default `AUDIT_WORKER_CONCURRENCY = 1` per container instance (`max-instances=2` provides up to 2 parallel workers across the service while keeping peak ~229 MiB table memory strictly under `512 MiB` per Constitution Principle VI).
    6. **CSV Delimiter Auto-Detection (`csv.Sniffer`)**: Sniff `,`, `;`, and `\t` delimiters on the first `4,096` characters of decoded CSV text via `csv.Sniffer().sniff(text[:4096], delimiters=",;\t")`, falling back deterministically to `,` on `csv.Error`.
- **Next Active Phase**:
  - **Post-Phase 4 Architectural Sync (`T029a`–`T029b`) -> Phase 5: User Story 3 — Fast Job Polling & Tenant-Isolated Audit Report Retrieval (`T030`–`T039`, P3)**: Execute Red-Green tasks `T029a`–`T029b` to clear the Phase 4 checkpoint, then proceed to Phase 5 (`T030`–`T039`).

---

## 6. Operational Guidelines for Future Sessions

1. **Mandatory Global Skills Orchestration**:
   - For backend route reviews and async validation: invoke `fastapi-async-review`.
   - For defensive security verification and authentication checks: invoke `security-audit` or `security-audit-reviewer`.
   - For code diffs and PR quality assessments: invoke `code-review`.
   - For domain schema updates or migrations: invoke `data-model-architect`.
   - For Cloud Run, GCS, Secret Manager, or IAM policy updates: invoke `gcp-infra-iam-spec`.
   - For new feature technical planning: invoke `spec-feature-architect`.
   - For analytical executive reporting prompts: invoke `vertex-prompt-engineer`.
2. **Mandatory Context7 Documentation Lookup ([`.agents/rules`](.agents/rules))**:
   - Whenever implementing or refactoring code involving **FastAPI**, **Pydantic v2**, **SQLAlchemy 2.0** (2.0 syntax, `select()`, `AsyncSession`, `Mapped`), **React / TypeScript / Tailwind CSS**, or **Google Cloud Run / Cloud Storage**, ALWAYS query the **Context7 MCP server** (`resolve-library-id` -> `query-docs`) first to verify up-to-date syntax and avoid deprecated patterns.
3. **Spec Kit Workflow Discipline**:
   - Use the Spec Kit skills (`speckit-specify`, `speckit-clarify`, `speckit-plan`, `speckit-tasks`, `speckit-analyze`, `speckit-implement`, `speckit-converge`, `speckit-checklist`) to manage feature lifecycles.
   - Before writing or modifying any application code, verify that [`specs/domain.md`](specs/domain.md) and [`specs/openapi.yaml`](specs/openapi.yaml) reflect the target behavior.
4. **Strict Red-Green-Refactor Execution**:
   - Never implement a service method or API endpoint before its corresponding contract, unit, and integration tests are written and confirmed to fail.
   - Mark tasks `[x]` in [`specs/001-auth-and-demo-session/tasks.md`](specs/001-auth-and-demo-session/tasks.md) immediately as each task is completed and verified.
5. **Quality & Security Verification Commands**:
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
6. **Language Policy Maintenance**:
   - Keep all new and modified files 100% in English per Constitution Principle I.