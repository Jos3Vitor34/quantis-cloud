# CLAUDE.md — Quantis Cloud Execution Protocol

> Last synced with repository state: 2026-10-29 (commit `1a5beca`, end of Phase 2). If this file disagrees with the code, the code and `specs/` win — then fix this file.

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
   - **Minimal Code (Green)**: Write only the minimal production logic in `backend/app/` or `frontend/src/` needed to make the test pass. For any UI implementation in `frontend/src/`, activate `/plugin install frontend-design@claude-plugins-official` to govern component aesthetics and accessibility. Verify green status immediately.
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

Local stack: `docker compose up -d postgres`, then (once T012 / T018 exist) `alembic upgrade head` and `uvicorn app.main:app --reload --port 8000` from `backend/`. Backend tooling runs from the repo-root `.venv` (Python 3.12; installed with `uv pip install --python .venv\Scripts\python.exe -e "backend[dev]"`). Install the git hook once per clone with `uvx pre-commit install`. End-to-end scenarios live in `quickstart.md`.

## 6. Current Project State (as of 2026-10-29)

**Phase: Phase 2 (Foundational) complete — 20 / 51 tasks done.** The backend foundation is in place (settings, async DB, models, migration `0001`, security primitives, schemas, `get_current_user`, app factory, test harness) plus the frontend auth types. There are no endpoints yet (`api_router` is empty until T026), and `sample_data/` does not exist.

### Repository contents
| Path | What it is |
| :--- | :--- |
| `GEMINI.md` | Architect context (stack table, principles, planned layout, task roadmap). |
| `.specify/` | Spec Kit v1.2.3: constitution, templates, PowerShell helper scripts (`script: ps`), workflow. Default integration is `agy`; `claude` is also installed. |
| `.agents/skills/` | Gemini-side skills: Spec Kit set plus `data-model-architect`, `gcp-infra-iam-spec`, `security-audit-reviewer`, `spec-feature-architect`, `spec-verifier`, `vertex-prompt-engineer`. `.agents/rules` mandates Context7 doc lookups. |
| `.claude/skills/` | Claude-side Spec Kit skills (`speckit-analyze/checklist/clarify/constitution/converge/implement/plan/specify/tasks/taskstoissues`). |
| `specs/` | `domain.md`, `openapi.yaml`, and `001-auth-and-demo-session/`. |
| `backend/` | `app/core/{config,database,security,exceptions}.py`, `app/models/{base,user,refresh_token}.py`, `app/schemas/{user,auth}.py`, `app/api/{deps.py,v1/router.py}`, `app/main.py` (`create_app()` + module-level `app`), `alembic/` (async env, migration `0001`), `tests/{unit,contract,integration}` + `conftest.py`/`utils.py`, `pyproject.toml` (strict ruff/mypy, pytest-asyncio auto mode), `Dockerfile`. `services/` and `api/v1/endpoints/` are still empty. |
| `frontend/` | React 18 + TS strict + Vite + Tailwind v4 (`@tailwindcss/vite`) + Vitest/RTL/jsdom, ESLint `strictTypeChecked` (`no-explicit-any`), `Dockerfile` + `nginx.conf` (SPA fallback on 8080). `src/types/auth.ts` (contract types + `API_BASE_URL`) and `tests/types.test.ts` exist; `src/main.tsx` is still a placeholder. |
| `.env.example`, `docker-compose.yml`, `.pre-commit-config.yaml` | Env template; Compose with `postgres:16-alpine`, `quantis-api` (:8000), `quantis-web` (:5173); gitleaks `v8.30.1` + ruff `v0.17.3` hooks (ruff scoped to `backend/`). |
| `.venv/` | Git-ignored; **Python 3.12.15** with `backend[dev]` installed (editable). |

Git history on `main`: governance/tooling, the six Phase 1 setup commits (`a012b76`..`32b7acc`), and the Phase 2 commits (`419581c`..`1a5beca`). Working tree was clean at last sync.

### Feature `001-auth-and-demo-session` — design status
Spec (3 user stories, FR-001–FR-011, SC-001–SC-005), clarifications, research, plan (Constitution check all PASS), data model, quickstart and the 51-task list are all done. Spec status header still says "Draft", though the requirements checklist is fully ticked.

| Phase | Tasks | Done | Content |
| :--- | :--- | :--- | :--- |
| 1 Setup | T001–T006 | 6 ✅ | Scaffold `backend/` + `frontend/`, `pyproject.toml`, `package.json`, `.env.example`, Docker/Compose, pre-commit |
| 2 Foundational | T007–T020 | 14 ✅ | config, DB session, `User`/`RefreshToken` models, Alembic `0001`, `security.py` (tests T013 first), schemas, `get_current_user`, app factory, `conftest.py`, TS types |
| 3 US1 (P1, MVP) | T021–T030 | 0 | Demo login: Red tests → rate limiter → `create_demo_session` → `/demo` + `/me` → Demo UI |
| 4 US2 (P2) | T031–T039 | 0 | Register + login: tests → schemas → service → endpoints → UI |
| 5 US3 (P3) | T040–T047 | 0 | Refresh rotation + logout: tests → schemas → service → endpoints → 401 interceptor |
| 6 Polish | T048–T051 | 0 | OpenAPI parity test, ruff/mypy/eslint/tsc/pytest/vitest gates, quickstart validation |

**Next action**: Phase 3 (US1, MVP), Red tests first: T021–T023, then T024 onward. Phase 2 code review verdict was "With fixes" (no Critical issues); the Important fixes (CORS `Retry-After`, zero-lifetime token, bounded settings) landed in a follow-up commit, and the remaining items are in §8. Frontend UI tasks (T028, T029) require the `frontend-design` plugin per §9.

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

**Environment**
- Python 3.12 `.venv` is in place (recreated by `agy`). Node is v24 (spec says 20+, fine); Docker Desktop 29.8.2 must be running for Compose builds.
- Host is Windows; the primary shell is PowerShell. Use PowerShell syntax in docs/commands (`;` not `&&` on PS 5.1, backtick line continuation). Spec Kit scripts are in `.specify/scripts/powershell/`.

**Test harness (Phase 2)**
- DB-backed tests need `docker compose up -d postgres`. `tests/conftest.py` recreates a `quantis_test` database per run (`Base.metadata.create_all`) and gives each test a `NullPool` engine plus an outer transaction rolled back at teardown (`join_transaction_mode="create_savepoint"`), so service code may `commit()`. Fixtures: `db_session`, `app`, `client` (httpx ASGI, DB dependency overridden).
- `conftest.py` exports `ENV`/`DATABASE_URL`/`JWT_SECRET_KEY` at import time because `app.main` builds `app = create_app()` on import. `tests/utils.py::build_app` imports `create_app` lazily for the same reason.
- Pure unit tests (`tests/unit`) must not use `db_session`, so they run without Docker. Migration tests (`test_migrations.py`) are synchronous on purpose (async `env.py` uses `asyncio.run`).
- `get_settings()` and `get_engine()`/`get_sessionmaker()` are `lru_cache`d; tests that change env must call `cache_clear()`.
- `AuthError(error_code, detail, status_code=401, headers=None)` in `core/exceptions.py` is the way to raise `ErrorResponse` errors; `create_app()` renders it. It is not in `plan.md`'s tree. FastAPI's native 422 shape is intentionally untouched.
- `CORS_ORIGINS` is a JSON array in the environment (pydantic-settings decodes lists as JSON).

**Under-specified items to resolve before or during the relevant task**
- *Rate limiter* (T024) is settled: in-memory per-instance sliding window, IP hash `sha256(f"{ip}:{JWT_SECRET_KEY}")` (`research.md:66`, `plan.md:41`); up to 2× burst under `max-instances=2` is accepted. The `X-Forwarded-For` first hop is client-spoofable; that risk is a spec-level matter for `agy`.
- *Password complexity* is now in `openapi.yaml` as a `pattern` (`^(?=.*[A-Za-z])(?=.*\d).{8,128}$`). Mirror it in the Pydantic schema so T048 parity holds.
- *`VALIDATION_ERROR`* remains in the `ErrorResponse` enum but nothing emits it: per the `agy` ruling, `422` keeps FastAPI's native `ValidationErrorResponse` shape. T048 parity must account for FastAPI naming it `HTTPValidationError`.
- *Logout* with an unknown/invalid token returns `401` per OpenAPI, while an already-revoked token behavior is unspecified (T042).
- *Missing from tasks*: CI workflow (`.github/workflows/` is in the constitution's layout) and `sample_data/` are not covered by any 001 task.

**Open follow-ups** (each belongs to the task that creates the thing it touches)
- *T025 / T044 (demo clamps)*: `create_access_token(expires_in=...)` now raises `ValueError` for a non-positive lifetime. Compute the demo clamp as `min(15m, created_at + DEMO_SESSION_TTL_MINUTES - now)` from the same setting `get_current_user` reads, and refuse to issue a token instead of passing a zero or negative value.
- *T033 / T035 (login hardening)*: `hash_password`/`verify_password` are synchronous and CPU-heavy (64 MiB, t=3, p=4), so call them via `asyncio.to_thread`. For non-enumerating login, verify against a constant dummy hash when the email is unknown or the user is demo, so timing does not reveal which case occurred.
- *For `agy`*: `ENV` defaults to `local`, so the production secret guard is skipped if a deployment forgets `ENV=production`. Set it explicitly in the Cloud Run deploy spec, or decide whether the variable should be required. `core/exceptions.py` (`AuthError`) is missing from `plan.md`'s tree. FastAPI's default 404/405 bodies have no `error_code`.
- *Optional hardening (reviewer minor)*: PyJWT `iat` has no leeway, so clock skew across two Cloud Run instances could reject a fresh token (`leeway=5`); `ErrorCode` lives in `schemas`, which `core` imports (layer inversion); the engine is never disposed on shutdown (lifespan hook); `ValidationErrorResponse` is not mirrored in `frontend/src/types/auth.ts` (needed by T038); no DB CHECK enforces the non-empty Argon2id `hashed_password`.
- *T030*: remove `passWithNoTests` from `frontend/vite.config.ts` once the first real test exists (it can mask a vanished suite).
- *Maintenance*: after changing backend dependencies run `uv lock` in `backend/` and commit `uv.lock` (the Dockerfile uses `uv sync --frozen`). Keep `ruff==0.17.3` in `pyproject.toml` in lockstep with the ruff rev in `.pre-commit-config.yaml`. No CSP header is set on the frontend because the API origin is undecided.

## 9. Operational Guidelines
1. **Look up docs first**: `.agents/rules` requires querying the Context7 MCP server (`resolve-library-id` → `query-docs`) before writing FastAPI, Pydantic v2, SQLAlchemy 2.0, React/TypeScript/Tailwind, or Cloud Run/GCS code. If Context7 is not connected in the session, say so and fall back to official docs rather than relying on memory.
2. **Tooling & Skills Synergy**:
   - **Frontend Design Plugin**:
     - Whenever assigned to tasks touching `frontend/src/` (components, pages, styling, layout, UX), load and enforce `/plugin install frontend-design@claude-plugins-official` before writing or modifying UI code.
     - Follow its design consistency standards alongside the project stack (Tailwind v4, React 18, TypeScript strict).
   - **Spec Kit Skills**: Available skills include `speckit-specify`, `-clarify`, `-plan`, `-tasks`, `-analyze`, `-implement`, `-converge`, `-checklist`, `-constitution`. Prefer `speckit-analyze` if specs look inconsistent and `speckit-converge` when reconciling tasks with implementation state. Remember: spec-level architectural changes route back to Antigravity (`agy`).
   - **Superpowers Skills**: Trigger Superpowers workflows for execution:
     - `test-driven-development`: Mandatory for executing any implementation task (`T007`–`T047`).
     - `systematic-debugging`: Trigger whenever a test fails unexpectedly or a type-check error arises.
     - `requesting-code-review`: Trigger before declaring a phase milestone complete (Phase 1–6 gates).
3. **Before every commit**: Run the §5 gates for the area touched; never commit `.env` or secrets; do not bypass pre-commit hooks once T006 lands. Commit messages in English; reference task IDs (e.g. `feat(auth): [T014] implement security primitives`).
4. **Don't start the next phase** until the current phase's checkpoint passes. US1 (MVP) is validated by Scenario 1 in `quickstart.md`.
5. **Keep this file current**: After each phase completes, update §6 (progress table, next action) and remove resolved items from §8.
