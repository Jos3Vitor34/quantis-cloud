# CLAUDE.md — Quantis Cloud Execution Protocol

> Last synced with repository state: 2026-10-28 (commit `5b6b3e9`). If this file disagrees with the code, the code and `specs/` win — then fix this file.

## 1. Operating Role & Hierarchy
- **Role**: Senior Implementation Engineer & Code Builder (Phase 1–6 implementations) operating under the **Superpowers framework** (sub-agent execution, rigorous TDD, atomic commits).
- **Architect & Spec Owner**: Antigravity Gemini (`agy`). It owns `specs/`, DB models design, GCP IAM, AI prompts and security reviews (Constitution Principle IV).
- **Language Mandate**: 100% English for all code, schemas, tests, commits, and comments.
- **Boundary**: Implement strictly against `specs/`. If a spec is ambiguous, contradictory, or wrong, stop and report it to the user (see §8) instead of silently editing `specs/` or guessing. The only edit to `specs/` expected from the builder is ticking `[x]` in `tasks.md`.

## 2. Canonical Contracts & Sources of Truth
- System Context: `GEMINI.md` (architect's view; parts are stale — see §8)
- Governance: `.specify/memory/constitution.md` (v1.0.0, ratified 2026-10-24)
- Domain Invariants: `specs/domain.md`
- API Contracts: `specs/openapi.yaml` (byte-identical to `specs/001-auth-and-demo-session/contracts/openapi.yaml`; keep them in sync)
- Active Tasks: `specs/001-auth-and-demo-session/tasks.md`
- Feature design docs (all in `specs/001-auth-and-demo-session/`): `spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `checklists/requirements.md`

## 3. Core Technical Invariants
- **Backend Stack**: Python 3.12, FastAPI, SQLAlchemy 2.0 (`AsyncSession`, declarative `Mapped[...]`, `asyncpg`), Alembic, Pydantic v2 (strictly `.model_dump()`, never v1 `.dict()`), `pydantic-settings`, `PyJWT`, `httpx`.
- **Frontend Stack**: React 18+, TypeScript 5.x (`strict: true`, no `any`), Vite, Tailwind CSS, React Router, Vitest + React Testing Library.
- **Security & Cryptography**: Passwords hashed exclusively with Argon2id (`pwdlib[argon2]`, `time_cost=3`, `memory_cost=65536`, `parallelism=4`). HS256 JWT (15m TTL) paired with opaque 384-bit refresh tokens (`secrets.token_urlsafe(48)`) stored as SHA-256 hex digests (`token_hash`) with single-use rotation. No hardcoded secrets (`.env` git-ignored, `.env.example` versioned, prod secrets from Secret Manager). Pre-commit must run `gitleaks` + `ruff`.
- **FinOps Constraints**: Scale-to-zero Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`), total spend < $10/month. Forbidden: Cloud SQL, Memorystore/Redis, Global HTTP LB, Cloud Armor. DB is PostgreSQL 16+ (Neon in prod, Docker Compose locally).
- **Environment abstraction**: `ENV=local` → local `/tmp/uploads` + FastAPI `BackgroundTasks`; `ENV=production` → GCS Signed URLs v4 + Cloud Tasks (OIDC). Not needed until post-001 features.

## 4. Development Workflow (Spec Kit Ingestion & Superpowers TDD)

1. **Spec Ingestion (Read-Only)**:
   - Always load the target task from `specs/001-auth-and-demo-session/tasks.md` and read the corresponding section in `plan.md` / `contracts/openapi.yaml`.
   - Treat specs as read-only. Never rewrite schemas or business requirements; if a gap is found, follow §8 protocol.
2. **Superpowers TDD Workflow (Strict Red-Green-Refactor)**:
   - **Test-First (Red)**: Write unit, contract, or integration tests (`pytest` / `vitest`) strictly reflecting the spec acceptance criteria. Execute the test and verify it fails with the expected assertion error.
   - **Minimal Code (Green)**: Write only the minimal production logic in `backend/app/` or `frontend/src/` needed to make the test pass. Verify green status immediately.
   - **Refactor & Quality Gate**: Clean up code structure, enforce typing, run `ruff`/`mypy`/`eslint`/`tsc`, and ensure no regressions occurred.
3. **Atomic Scope & Commits**:
   - Work strictly on one task at a time (or marked `[P]` batches).
   - Use Superpowers-style conventional commits referencing the task ID (e.g., `feat(auth): [T014] implement argon2id password hashing`).
4. **Task Tracking**: Mark completed tasks `[x]` in `specs/001-auth-and-demo-session/tasks.md` immediately after verification passes.

## 5. Verification Commands

### Backend (`backend/`)
- `pytest -v`
- `ruff check .`
- `ruff format --check .`
- `mypy app tests`

### Frontend (`frontend/`)
- `npm run lint`
- `npx tsc --noEmit`
- `npx vitest run`

Local stack (once T005 exists): `docker compose up -d postgres`, then `alembic upgrade head` and `uvicorn app.main:app --reload --port 8000` from `backend/`. End-to-end scenarios live in `quickstart.md`.

## 6. Current Project State (as of 2026-10-28)

**Phase: specification complete, implementation NOT started — 0 / 51 tasks done.** No `backend/`, `frontend/`, `.env.example`, `docker-compose.yml`, `.pre-commit-config.yaml`, or `sample_data/` exist yet. The repo contains only governance, specs, and AI-tooling config.

### Repository contents
| Path | What it is |
| :--- | :--- |
| `GEMINI.md` | Architect context (stack table, principles, planned layout, task roadmap). |
| `.specify/` | Spec Kit v1.2.3: constitution, templates, PowerShell helper scripts (`script: ps`), workflow. Default integration is `agy`; `claude` is also installed. |
| `.agents/skills/` | Gemini-side skills: Spec Kit set plus `data-model-architect`, `gcp-infra-iam-spec`, `security-audit-reviewer`, `spec-feature-architect`, `spec-verifier`, `vertex-prompt-engineer`. `.agents/rules` mandates Context7 doc lookups. |
| `.claude/skills/` | Claude-side Spec Kit skills (`speckit-analyze/checklist/clarify/constitution/converge/implement/plan/specify/tasks/taskstoissues`). |
| `specs/` | `domain.md`, `openapi.yaml`, and `001-auth-and-demo-session/`. |
| `.venv/` | Git-ignored and empty (only `pip`), **built on Python 3.14.3 — wrong version, see §8**. |

Git history is 5 commits on `main`, all governance/tooling (no application code). Working tree was clean at last sync.

### Feature `001-auth-and-demo-session` — design status
Spec (3 user stories, FR-001–FR-011, SC-001–SC-005), clarifications, research, plan (Constitution check all PASS), data model, quickstart and the 51-task list are all done. Spec status header still says "Draft", though the requirements checklist is fully ticked.

| Phase | Tasks | Done | Content |
| :--- | :--- | :--- | :--- |
| 1 Setup | T001–T006 | 0 | Scaffold `backend/` + `frontend/`, `pyproject.toml`, `package.json`, `.env.example`, Docker/Compose, pre-commit |
| 2 Foundational | T007–T020 | 0 | config, DB session, `User`/`RefreshToken` models, Alembic `0001`, `security.py` (tests T013 first), schemas, `get_current_user`, app factory, `conftest.py`, TS types |
| 3 US1 (P1, MVP) | T021–T030 | 0 | Demo login: Red tests → rate limiter → `create_demo_session` → `/demo` + `/me` → Demo UI |
| 4 US2 (P2) | T031–T039 | 0 | Register + login: tests → schemas → service → endpoints → UI |
| 5 US3 (P3) | T040–T047 | 0 | Refresh rotation + logout: tests → schemas → service → endpoints → 401 interceptor |
| 6 Polish | T048–T051 | 0 | OpenAPI parity test, ruff/mypy/eslint/tsc/pytest/vitest gates, quickstart validation |

**Next action**: Phase 1, starting at T001 (after fixing the Python 3.12 environment, §8).

## 7. Contract Digest (verify against `specs/` before coding)

**Endpoints** (all `/api/v1/auth/*`): `POST /register` (201, `UserResponse`, no tokens) · `POST /login` (200 `TokenResponse`) · `POST /demo` (200 `TokenResponse`, rate-limited) · `POST /refresh` (200 `TokenResponse`) · `POST /logout` (200 `MessageResponse`) · `GET /me` (Bearer, `UserResponse`). Tokens travel in JSON bodies, not cookies.

**Entities**: `users` (`id` UUID PK, `email` VARCHAR(255) unique+indexed, `hashed_password` VARCHAR(255), `is_demo` indexed, `created_at`/`updated_at` TIMESTAMPTZ) and `refresh_tokens` (`id`, `user_id` FK CASCADE, `token_hash` VARCHAR(64) unique, `expires_at`, `revoked_at` nullable, `created_at`). `AuditJob`, `Anomaly`, `WebhookLog` are reserved for later features — do not create them in 001.

**Key invariants**
- Email: `strip().lower()` before validation, uniqueness, persistence and lookup.
- Password: 8–128 chars, ≥1 letter and ≥1 digit; `hashed_password` never leaves the service layer or appears in responses/logs.
- Access JWT claims: `sub`, `email`, `is_demo`, `iat`, `exp`, `jti`, `type="access"`; `expires_in` is seconds (900 default).
- Refresh: standard users 7 days; valid iff `revoked_at IS NULL` and `now < expires_at`. Rotation sets `revoked_at` on the old row and inserts the new one in the **same transaction**. Logout sets `revoked_at`.
- Demo users: email `demo-<uuid>@demo.quantis.local`, locked random Argon2id hash, `is_demo=true`. Hard TTL `created_at + 1h` enforced in `get_current_user` and `/refresh`; refresh `expires_at` capped at `user.created_at + 1h`; access token `exp = min(now+15m, created_at+1h)`. Demo users can never use `/login` (explicit `is_demo` check). Sample data is unlocked by the flag/claim, never cloned per login.
- Rate limit: `POST /demo` is 10/hour/client IP (SHA-256-hashed IP; `X-Forwarded-For` first hop on Cloud Run, else `request.client.host`) → `429` + `Retry-After` + `AUTH_DEMO_RATE_LIMITED`. No Redis.
- Login failures must be non-enumerating (`401 AUTH_INVALID_CREDENTIALS` for unknown email, wrong password, or demo account).
- Error codes: `AUTH_EMAIL_ALREADY_EXISTS`, `AUTH_INVALID_CREDENTIALS`, `AUTH_TOKEN_INVALID`, `AUTH_TOKEN_EXPIRED`, `AUTH_TOKEN_REVOKED`, `AUTH_DEMO_SESSION_EXPIRED`, `AUTH_DEMO_RATE_LIMITED`, `VALIDATION_ERROR`. `ErrorResponse` = `{detail, error_code}`; `422` uses `ValidationErrorResponse` (`detail` is an array).

**Planned layout**: `backend/app/{main.py, core/{config,database,security,rate_limit}.py, models/{base,user,refresh_token}.py, schemas/{auth,user}.py, services/auth_service.py, api/{deps.py, v1/{router.py, endpoints/auth.py}}}`, `backend/tests/{conftest.py, unit/, contract/, integration/}`, `backend/alembic/`; `frontend/src/{types/auth.ts, services/authApi.ts, context/AuthContext.tsx, pages/{LoginPage,RegisterPage}.tsx, components/DemoSessionBanner.tsx}`, `frontend/tests/AuthFlow.test.tsx`. See `plan.md` for the authoritative tree.

## 8. Known Gaps, Gotchas & Open Questions

**Environment (act before T001)**
- Python 3.12 is **not installed** (`py -3.12` fails) and `.venv` is Python 3.14.3 and empty. `uv` 0.13.5 is available: recreate with `uv venv --python 3.12 .venv` (replaces the 3.14 venv; confirm with the user first, it deletes the existing one). Node is v24 (spec says 20+, fine); Docker 29.8.2 is installed.
- Host is Windows; the primary shell is PowerShell. Use PowerShell syntax in docs/commands (`;` not `&&` on PS 5.1, backtick line continuation). Spec Kit scripts are in `.specify/scripts/powershell/`.

**Stale or inconsistent docs (do not "fix" specs unilaterally — tell the user)**
- `GEMINI.md` §4 says `git init` hasn't been run and 0 commits exist; the repo is in fact initialized with 5 commits. It also lists `.claude/CLAUDE.md` as the planned location; the constitution does too, but the actual file is root `CLAUDE.md` (this file).
- `.gitignore` and `.agents/rules` contain Portuguese text, violating Principle I; normalize to English only when touching those files.

**Under-specified items to resolve before or during the relevant task**
- *Test database* (T019): spec doesn't say whether tests run against Postgres (Docker) or SQLite/aiosqlite. `pyproject` deps in T002 include no SQLite driver; default to Postgres via Compose unless the user says otherwise.
- *Rate-limiter storage* (T024): `research.md` says "PostgreSQL/in-memory hybrid" but `data-model.md` defines only two tables and one migration. An in-memory sliding window is per-instance, so with `max-instances=2` the effective limit can be up to 2× — decide whether that's acceptable. Also unspecified: which secret salts the IP hash (likely `JWT_SECRET_KEY` or a new setting — would need `.env.example` + T007 update).
- *Password complexity*: "≥1 letter and ≥1 digit" is in `domain.md`/`data-model.md`/tasks but `openapi.yaml` only encodes `minLength/maxLength` (no `pattern`). Enforce it in the Pydantic validator and flag the gap, because the contract-parity test (T048) compares the generated schema to the YAML.
- *`VALIDATION_ERROR`* is in the `ErrorResponse` enum, yet `422` responses are documented as `ValidationErrorResponse` (FastAPI default shape). Clarify which shape handlers should emit before T018.
- *Logout* with an unknown/invalid token returns `401` per OpenAPI, while an already-revoked token behavior is unspecified (T042).
- *Missing from tasks*: CI workflow (`.github/workflows/` is in the constitution's layout) and `sample_data/` are not covered by any 001 task.

## 9. Operational Guidelines
1. **Look up docs first**: `.agents/rules` requires querying the Context7 MCP server (`resolve-library-id` → `query-docs`) before writing FastAPI, Pydantic v2, SQLAlchemy 2.0, React/TypeScript/Tailwind, or Cloud Run/GCS code. If Context7 is not connected in the session, say so and fall back to official docs rather than relying on memory.
2. **Tooling & Skills Synergy**:
   - **Spec Kit Skills**: Available skills include `speckit-specify`, `-clarify`, `-plan`, `-tasks`, `-analyze`, `-implement`, `-converge`, `-checklist`, `-constitution`. Prefer `speckit-analyze` if specs look inconsistent and `speckit-converge` when reconciling tasks with implementation state. Remember: spec-level architectural changes route back to Antigravity (`agy`).
   - **Superpowers Skills**: Trigger Superpowers workflows for execution:
     - `test-driven-development`: Mandatory for executing any implementation task (`T007`–`T047`).
     - `systematic-debugging`: Trigger whenever a test fails unexpectedly or a type-check error arises.
     - `requesting-code-review`: Trigger before declaring a phase milestone complete (Phase 1–6 gates).
3. **Before every commit**: Run the §5 gates for the area touched; never commit `.env` or secrets; do not bypass pre-commit hooks once T006 lands. Commit messages in English; reference task IDs (e.g. `feat(auth): [T014] implement security primitives`).
4. **Don't start the next phase** until the current phase's checkpoint passes. US1 (MVP) is validated by Scenario 1 in `quickstart.md`.
5. **Keep this file current**: After each phase completes, update §6 (progress table, next action) and remove resolved items from §8.
