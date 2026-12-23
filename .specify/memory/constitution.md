<!--
Sync Impact Report
- Version change: 2.0.0 -> 2.0.1 (2026-12-23; PATCH: drops unused Pandas dependency from stack
  documentation without replacing it or changing runtime behavior, see Versioning Policy)
- Modified principles: None
- Modified sections:
  - Core Tech Stack & Architectural Boundaries:
    - Analytical Engine: removed `Pandas` (`NumPy, OpenPyXL`).
    - AI Advisor: updated wording from `Pandas metrics` to `deterministic statistical metrics`.
  - Monorepo Structure & Operational Workflow:
    - `backend/` summary updated from `FastAPI + Pandas + Vertex AI + Alembic` to
      `FastAPI + NumPy + Vertex AI + Alembic`.
- Added sections: None
- Removed sections: None
- Rationale: `backend/` has zero `pandas` imports; all spreadsheet parsing and statistical checks
  already run on Python stdlib, NumPy, and OpenPyXL. Removing `pandas` aligns the documented stack
  with production code and drops an unused heavy dependency (decided during PR #52 and PR #53
  reviews).
- Migration plan: remove `pandas` from `backend/pyproject.toml`, refresh `backend/uv.lock`, and
  update residual comments and `CLAUDE.md` on branch `chore/remove-pandas`.
- Follow-up TODOs: Claude Code completes the `backend/` and `CLAUDE.md` cleanup on
  `chore/remove-pandas`.

Previous amendment
- Version change: 1.1.0 -> 2.0.0 (2026-12-22; MAJOR: replaces a security rule, see Versioning Policy)
- Modified principles:
  - V. Security by Design: *Direct-to-Storage* (uploads through Signed `PUT` URLs) replaced by
    *Bounded Ingestion* (uploads through the API within limits checked before parsing).
- Rationale: uploads have gone through the API since feature 002. Every body is now bounded before
  it is parsed, and magic bytes and ZIP expansion are checked before anything is stored, which a
  direct `PUT` could only check afterwards. The memory peak is the audit itself, not the upload.
- Migration plan: none. The code (`core/body_guard.py`, `file_validator`) and feature 002's
  contract already work this way.

Previous amendment
- Version change: 1.0.0 -> 1.1.0
- Modified principles:
  - II. Contract-First Spec-Driven Development (SDD): Replaced unimplemented `WebhookLog` example with implemented `RefreshToken`, `TransactionBatchEvaluation`, and `FlaggedTransactionAnomaly`.
- Modified sections:
  - Core Tech Stack & Architectural Boundaries:
    - Removed unimplemented outbound `httpx` webhooks from Backend & API boundary.
    - Updated AI Advisor default model from `Gemini 2.5 Flash` to `Gemini 4 Hydrogen` (ahead of Gemini 3.5/3.6/3.7 Flash retirement on 2027-01-28).
    - Added mandatory Expand-and-Contract backward-compatibility guardrail for Alembic migrations under Database.
    - Added Cloud Scheduler (GCP Free Tier, <= 3 jobs) for serverless lifecycle maintenance sweeps under Cloud & Async Infrastructure.
- Removed sections: None
- Follow-up TODOs: Execute Feature `005-operational-hardening-and-lifecycle` tasks in `specs/005-operational-hardening-and-lifecycle/tasks.md`.
-->
# Quantis Cloud (quantis-cloud) Constitution

**Status**: Active | **Methodology**: Spec-Driven Development (SDD) & TDD | **Author**: José Vitor Ferreira (Jos3Vitor34)
**Vision**: Serverless SaaS on GCP for statistical auditing and AI financial reports.

## Core Principles

### I. Strict English Policy & Code Quality
All artifacts in this repository MUST be written 100% in English. This rule applies without
exception to source code, identifiers (variables, functions, classes), database schemas, API
endpoints, commit messages, pull request descriptions, inline comments, automated tests, user
interface text, and documentation (`specs/`, `README.md`, `CLAUDE.md`).
- **Python**: Code MUST pass `ruff` linting/formatting and strict static type checking via `mypy`
  and Pydantic v2.
- **Frontend**: Code MUST pass `eslint` and strict TypeScript type checking (`tsc --noEmit`).
- **Rationale**: Uniform English standards and strict static analysis eliminate ambiguity across
  polyglot stacks and multi-agent workflows.

### II. Contract-First Spec-Driven Development (SDD)
No application code may be written before updating the corresponding specifications in `specs/`,
which serve as the Single Source of Truth:
- `specs/domain.md`: Defines domain entities (`User`, `RefreshToken`, `AuditJob`, `Anomaly`,
  `TransactionBatchEvaluation`, `FlaggedTransactionAnomaly`), invariants, and business logic rules.
- `specs/openapi.yaml`: Defines the OpenAPI 3.1 REST contract, which MUST be mirrored by FastAPI
  schemas and TypeScript frontend types.
- **Rationale**: Contract-first design prevents schema drift between backend services, async
  workers, and frontend clients.

### III. Test-First (TDD Red-Green-Refactor) (NON-NEGOTIABLE)
Contract tests and unit tests (`pytest`) MUST be authored and verified to fail before implementing
any underlying business or API logic.
- The Red-Green-Refactor cycle MUST be strictly enforced across all backend endpoints, analytical
  engine routines, and security validations.
- **Rationale**: Statistical auditing and financial reporting require deterministic correctness and
  regression immunity from day one.

### IV. AI Role Separation & Execution Boundaries
All AI agents contributing to `quantis-cloud` MUST respect strict separation of concerns:
- **Antigravity Gemini (Architect)**: Owns specifications (`specs/`), database models, GCP IAM
  policies, AI system prompts, and architectural/security reviews.
- **Claude Code (Builder/Executor)**: Owns terminal workflows, TDD test suites, FastAPI and React
  implementations strictly adhering to `specs/`, and linter/type-check verification passes.
- **Rationale**: Clear role boundaries prevent circular self-approval and ensure architectural
  specifications govern implementation details.

### V. Security by Design (NON-NEGOTIABLE)
Every component MUST enforce defense-in-depth security controls:
- **Zero Hardcoded Secrets**: `.env` files are strictly local and git-ignored (`.env.example` is
  versioned). Production secrets MUST be injected exclusively from GCP Secret Manager via
  `pydantic-settings`.
- **Authentication & Cryptography**: Passwords MUST be hashed with Argon2id (`pwdlib` or
  `passlib[argon2]`). Sessions MUST use short-lived JWT access tokens (15–30 minutes) paired with
  revocable hashed refresh tokens.
- **Spreadsheet Upload Hardening**:
  - *Bounded Ingestion*: Raw spreadsheet files are uploaded through the API. Every request body MUST
    be bounded before it is parsed (size limit per account tier, a valid access token and a few
    slots for large bodies), and magic bytes, file format and ZIP expansion MUST be validated before
    any byte reaches storage. Production exports MUST be downloaded via GCS Signed URLs v4 (`GET`).
    If the upload limit ever exceeds 32 MiB, Cloud Run's HTTP/1.1 request limit, uploads MUST move
    to GCS Signed URLs v4 (`PUT`).
  - *Magic Bytes*: Binary headers MUST be verified before ingestion rather than trusting file
    extensions.
  - *Formula Injection*: Cells starting with `=`, `+`, `-`, or `@` MUST be neutralized prior to
    export or rendering.
  - *Payload Limits*: Strict file size and row count limits MUST be enforced to prevent Out-of-Memory
    (OOM) Denial-of-Service on Cloud Run.
- **Git Hooks**: Pre-commit hooks MUST run `gitleaks` (or `detect-secrets`) and `ruff` before any
  commit is created.
- **Rationale**: Financial spreadsheet ingestion exposes high-risk attack surfaces (CSV/XLSX
  formula injection, malformed binaries, memory exhaustion) that require mandatory guardrails.

### VI. GCP FinOps & Scale-to-Zero Cost Guardrails
Infrastructure and service configuration MUST maintain total cloud expenditure under $10/month
(targeting the GCP Free Tier):
- **No Hourly-Billed Idle Resources**: Cloud SQL, Memorystore (Redis), and Global HTTP Load
  Balancers are strictly FORBIDDEN.
- **Scale-to-Zero Compute**: `quantis-api` and `quantis-web` MUST run on Cloud Run in `us-central1`
  with `min-instances=0` and `max-instances=2`.
- **Storage & Registry Lifecycle**: GCS buckets MUST enforce a 30-day auto-deletion lifecycle
  policy. Artifact Registry MUST enforce a cleanup policy retaining only the last 2 Docker images.
- **AI & Billing Controls**: A $5.00 GCP Billing Budget Alert MUST be configured prior to the first
  deployment. Strict token and rate limits MUST be enforced on Vertex AI calls for the public Demo
  account.
- **Rationale**: Serverless scale-to-zero architecture ensures predictable unit economics and
  prevents runaway cloud or LLM billing.

## Core Tech Stack & Architectural Boundaries

All components MUST adhere to the designated technology stack and service boundaries:

- **Backend & API**: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (Async), Alembic. Runs as a
  stateless REST API (`quantis-api` on Cloud Run) handling JWT auth, Signed URL generation, and OIDC
  worker and maintenance endpoints.
- **Analytical Engine**: NumPy, OpenPyXL. MUST execute 100% deterministic math to detect
  duplicates, missing values, and statistical outliers ($Z\text{-Score} > 3.0$ / IQR), generating
  highlighted Excel reports.
- **AI Advisor**: Google Vertex AI (Gemini 4 Hydrogen via `google-genai` SDK). Authenticates via GCP
  IAM Service Accounts and MUST use Pydantic Structured Outputs to translate deterministic
  statistical metrics into executive summaries (never performing raw math in the LLM).
- **Frontend**: React, TypeScript, Vite, Tailwind CSS. Packaged as a multi-stage Docker SPA (Node
  build to Nginx Alpine) deployed on Cloud Run (`quantis-web`), featuring 1-click Demo Login and
  direct GCS downloads via Signed URLs v4.
- **Database**: PostgreSQL (Neon Serverless Free Tier) with SSL connections from Cloud Run in
  production, and local PostgreSQL via Docker Compose in development. Because CD runs Alembic
  migrations before shifting Cloud Run traffic, every migration MUST follow Expand-and-Contract
  backward compatibility with the immediately preceding API revision.
- **Cloud & Async Infrastructure**: 100% GCP native using Cloud Run, Cloud Storage (GCS), Cloud
  Tasks, Cloud Scheduler (within the 3-job GCP Free Tier), and Secret Manager with strict
  environment abstraction:
  - `ENV=local`: Uses local `/tmp/uploads` storage and FastAPI `BackgroundTasks`.
  - `ENV=production`: Uses GCS Signed URLs v4, Cloud Tasks, and Cloud Scheduler with OIDC token
    authentication.

## Monorepo Structure & Operational Workflow

The repository MUST maintain the following canonical directory layout:

```text
quantis-cloud/
├── CLAUDE.md                  # Terminal rules & commands for Claude Code
├── .specify/memory/           # Spec Kit governance (constitution.md)
├── .github/workflows/         # CI (pytest, ruff, tsc) & CD (Cloud Run)
├── specs/                     # Single Source of Truth (domain.md, openapi.yaml)
├── backend/                   # FastAPI + NumPy + Vertex AI + Alembic (Docker)
├── frontend/                  # React + TypeScript + Vite + Tailwind (Docker)
├── sample_data/               # Datasets with intentional anomalies for demo/tests
├── .env.example               # Environment variables template
├── .pre-commit-config.yaml    # Gitleaks & Ruff hooks
└── docker-compose.yml         # Local stack (API + Web + Local Postgres)
```

## Governance

This Constitution defines the immutable architectural, security, and operational rules for
`quantis-cloud` and supersedes all other conventions or ad-hoc practices.
- **Compliance Validation**: All AI agents (Antigravity Gemini, Claude Code) and human contributors
  MUST validate every specification, implementation plan, task list, and code change against these
  principles prior to execution or merge.
- **Amendment Procedure**: Any modification to this Constitution requires an explicit pull request
  or governance command updating `.specify/memory/constitution.md`, accompanied by a clear rationale
  and migration plan for affected specs or code.
- **Versioning Policy**: Constitutional amendments follow Semantic Versioning (`MAJOR.MINOR.PATCH`):
  - `MAJOR`: Backward-incompatible principle removals, tech stack replacements, or security/FinOps
    guardrail relaxations.
  - `MINOR`: Addition of new principles, architectural sections, or materially expanded governance
    rules.
  - `PATCH`: Wording clarifications, formatting refinements, or typo fixes without semantic changes.
- **Runtime Guidance**: Operational terminal rules for Claude Code are maintained in
  `CLAUDE.md` and MUST remain subordinate to this Constitution.

**Version**: 2.0.1 | **Ratified**: 2026-10-24 | **Last Amended**: 2026-12-23
