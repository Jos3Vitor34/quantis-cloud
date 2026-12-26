# CLAUDE.md — Quantis Cloud Execution Protocol

> Last synced: 2026-12-26 (through PR #72). If this file disagrees with the code, the code and `specs/` win; then fix this file. History lives in git, in the pull requests and in the design docs listed in §6, not here.

## 1. Role & Hierarchy
- **Builder** (Claude Code): Senior Implementation Engineer under the **Superpowers framework** (rigorous TDD, atomic commits, subagents only when asked).
- **Architect & Spec Owner**: Antigravity Gemini (`agy`). Owns `specs/`, data models, GCP IAM, AI prompts and security reviews (Constitution Principle IV). `agy` signs off phases and syncs `GEMINI.md`.
- **Language**: 100% English for code, schemas, tests, commits and comments. User-facing pt-BR UI copy (`frontend/src/i18n/ptBR.ts`) is product content. Talk to the user in Portuguese.
- **Boundary**: implement strictly against `specs/`. If a spec is ambiguous, contradictory or wrong, stop and report it to the user (§8) — never silently edit `specs/` or guess. The builder's only expected `specs/` edit is ticking `[x]` in `tasks.md`.
- **User-directed work** without a `tasks.md` (e.g. polish, pt-BR) gets a design doc in `docs/superpowers/specs/` and a plan in `docs/superpowers/plans/`.

## 2. Sources of Truth
| What | Where |
| :--- | :--- |
| Governance | `.specify/memory/constitution.md` (v2.0.1) |
| Domain invariants | `specs/domain.md` |
| API contract (canonical) | `specs/openapi.yaml` — 21 operations, 20 error codes |
| Feature design docs | `specs/00N-*/{spec,plan,research,data-model,quickstart}.md`, `tasks.md`, `contracts/openapi.yaml` |
| Architect view | `GEMINI.md` (parts may lag; code + specs win) |

Per-feature contract copies and the tests that police them:
- 008 copy = canonical, byte-identical (`test_session_security_openapi.py`, also whole-API parity + live logout-all/change-password checks).
- 005 copy = canonical before 008: 19 operations, 19 error codes (`test_operational_hardening_openapi.py`, also live sweep/signed-export checks).
- 004 copy = canonical before 005 and 008 (`test_batch_anomaly_openapi.py`).
- What 008 added is listed once, in `tests/contract/openapi_helpers.py` (`FEATURE_008_*`).
- 003 copy = exact 001+002+003 subset, except the export that 005 superseded (`test_executive_reporting_openapi.py`).
- 002 copy = exact 001+002 subset (`test_audits_openapi.py`); 001 copy = exact `/auth/*` subset before 008 (`test_auth_openapi.py`).
- Descriptions are written only in `specs/openapi.yaml`, and every operation, parameter and field has one. After editing them, copy the change to the feature copies (their tests compare prose too) and run `python -m scripts.sync_openapi_docs` from `backend/`: it writes `app/openapi_docs.json`, which `core/openapi_docs.py` adds to `/openapi.json` (`test_openapi_docs.py`).
- Parity of the generated document compares structure, not `servers` or `info.contact`; its prose has its own test. `normalize_schema` (`tests/contract/openapi_helpers.py`) drops FastAPI's `format: binary` when `contentMediaType` is present (FastAPI ≥ 0.165).

## 3. Core Technical Invariants
- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0 async (`AsyncSession`, `Mapped[...]`, `asyncpg`; `<2.1`), Alembic, Pydantic v2 (`.model_dump()`, never `.dict()`), `pydantic-settings`, PyJWT, numpy/openpyxl, `google-genai` 3 with its `httpx2` client (`httpx` is for the tests only), `google-cloud-{storage,tasks}`.
- **Frontend**: React 18, TypeScript 5 strict (no `any`), Vite, Tailwind v4, React Router, Vitest + RTL, Playwright Test (e2e). Ledger design system: `FRONTEND_DESIGN.md`, `components/ui/*`, self-hosted Plus Jakarta Sans / DM Sans / Roboto Mono; Light, Dark ("Night Ledger") and System themes (`hooks/useTheme.ts`).
- **Security**: Argon2id only (`pwdlib[argon2]`, t=3, m=65536, p=4). HS256 access JWT (15 min) + opaque refresh token (`secrets.token_urlsafe(48)`, stored as SHA-256 `token_hash`, single-use rotation). No hardcoded secrets (`.env` ignored, `.env.example` versioned, prod secrets in Secret Manager). Pre-commit runs `gitleaks` + `ruff`.
- **Memory (1 GiB instance)**: `core/body_guard.py` bounds every request body before it is parsed (16 KiB; batches 5 MiB; uploads the tier's cap) and reads large ones only for signed-in callers, a few at a time. `services/workbook_guard.py` bounds what an .xlsx may keep. A new route that takes a bigger body needs a rule in `main._body_rules`; read workbooks through `LedgerWorkbook`, never `openpyxl.load_workbook`. It overrides openpyxl's private worksheet parser, so openpyxl stays `<3.2`.
- **FinOps**: Cloud Run `us-central1`, `min-instances=0`, `max-instances=2`, < $10/month. Forbidden: Cloud SQL, Memorystore/Redis, Global HTTP LB, Cloud Armor. PostgreSQL 16+ (Neon in prod, Compose locally).
- **Environment switch**: `ENV=local` → local files under `LOCAL_UPLOAD_DIR` + FastAPI `BackgroundTasks`; `ENV=production` → GCS (V4 signed URLs) + Cloud Tasks with OIDC. `Settings` refuses to start with `K_SERVICE` set and `ENV=local`.
- **Errors**: every error is `ErrorResponse {detail, error_code}`, including 422 (`VALIDATION_ERROR`, sanitized `"<loc>: <msg>; ..."`) and Starlette 400/404/405. Raise `AppError(error_code, detail, status_code=401, headers=None)` from `core/exceptions.py`.
- **Migrations are expand-only** (CD migrates before the candidate's smoke check, with the old revision still live). `tests/unit/test_migration_safety.py` fails any migration after `0004` that drops/renames/changes type or sets NOT NULL without a default, unless the file has `# migration-safety: allow-contract`.

## 4. Development Workflow
1. **Spec ingestion (read-only)**: load the task from the active `tasks.md` and the matching `plan.md` / `contracts/openapi.yaml` section.
2. **TDD (Red → Green → Refactor)**: write the test first and watch it fail on the expected assertion; write the minimal code; refactor and run the §5 gates. For UI work in `frontend/src/`, use the `frontend-design` skill. Mutation-check new guards where it is cheap.
3. **Atomic commits** referencing the task, conventional style: `feat(auth): [T014] implement argon2id password hashing`. Red and Green as separate commits is the house style.
4. **Tick `[x]`** in `tasks.md` right after verification.
5. Branch off `main` (never commit on `main`); merge through a PR. GitHub enforces it, for the owner too: the gitleaks, backend, frontend and e2e jobs must pass, with no force push. CI runs on `pull_request` to `main` and on push to `main`; CD follows a successful push run on `main`.

## 5. Verification
Backend (from `backend/`, with the repo-root `.venv`: `..\.venv\Scripts\python.exe -m <tool>`):
- `pytest -v` (needs `docker compose up -d postgres`; ~100 s for ~3,500 tests, 1 POSIX-only skip; coverage floor `fail_under = 93`)
- `ruff check .` · `ruff format --check .` · `mypy app tests`

Frontend (from `frontend/`): `npm run lint` · `npx tsc --noEmit` · `npx vitest run` (~650 tests) · `npm run test:e2e` (Playwright, see below).

Local stack: `docker compose up -d postgres`; then from `backend/` with `ENV=local`, `DATABASE_URL=postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis` and a random `JWT_SECRET_KEY`: `alembic upgrade head` and `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`; `npm run dev` on `:5173`. Open the app at `http://localhost:5173` (the only default `CORS_ORIGINS`). Install the hook once per clone: `uvx pre-commit install`. Scenarios: each feature's `quickstart.md`.

E2E (`frontend/e2e/demo.spec.ts`): health warm-up on load → demo sign-in → Q3 sample audit (14 findings, 9 Benford bars) → wire batch meter (92.55) → no horizontal scroll at 390 px (batches and both sample audits) → Portuguese switch (the batch volume on one line at 390 and 1280 px) → sign out → reload keeps the language. `e2e/fixtures.ts` fails on any console error, page error or CSP violation. Locally: Postgres + migrated DB, uvicorn on `127.0.0.1:8000`, the nginx image built with `VITE_API_BASE_URL=http://127.0.0.1:8000` run as `docker run -d -p 5173:8080 <image>`, then `npm run test:e2e`.

Load run (`backend/`, ~3 min, only Docker and Python): `docker build -t quantis-api .` then `python -m scripts.load_test --image quantis-api [--phases steady|heavy|saturation]`. Three k6 phases against one 1 GiB / 1 CPU API container; `load/limits.json` holds targets (warn) and ceilings (fail), `scripts/load_report.py` is the only judge. CI job `load`: always on `main`, on PRs only when `backend/`, `sample_data/` or `ci.yml` changed (`scripts/load_changes.py`).

Browser checks: the Playwright MCP needs Chrome, which is not installed. Use `playwright-core` (from the MCP's npx cache) with `channel: "msedge"`. Check accessibility-tree roles/names, tab order, `ErrorResponse` rendering, and no horizontal scroll at 390 px.

README screenshots (`docs/screenshots/`): 1440×900, dark theme picked in the header, one per language. Wait for the page's animations to finish (`document.getAnimations()`, each `.finished`), or the flagged row of the landing page comes out faded.

## 6. Current State (2026-12-26)
Features 001–008 and the user-directed work below are merged, signed off by `agy` and in production, and the repository is public. The log metrics and alerts of feature 007 (`specs/007-*/monitoring.md`) were created by hand and exist only in the GCP project.

| Work | Design docs | Key modules |
| :--- | :--- | :--- |
| 001 Auth & demo | `specs/001-*` | `auth_service`, `core/security`, `core/rate_limit`, `AuthContext` |
| 002 Spreadsheet audit | `specs/002-*` | `file_validator`, `statistical_engine`, `audit_service`, `demo_seed` |
| 003 Executive report & export | `specs/003-*` | `executive_report_service`, `excel_exporter`, `storage_service`, `task_dispatcher`, `endpoints/tasks` |
| 004 CI/CD & batch anomalies | `specs/004-*` | `ci.yml`, `cd.yml`, `batch_anomaly_service`, `endpoints/batches`, `BatchAnomalyPanel` |
| 005 Operational hardening | `specs/005-*` | `maintenance_service`, `endpoints/maintenance`, `test_migration_safety.py` |
| 006 Engine & tasks hardening | `specs/006-*` | `executive_report_service._prose_figures`, `batch_ground_truth_figures`, `task_dispatcher._CachedCertsRequest` |
| 007 Sign-in limits & security log | `specs/007-*` | `core/rate_limit`, `core/audit_log`, `endpoints/auth`, `cd.yml` (`quantis-web-runner`) |
| 008 Session security & password change | `specs/008-*` | `auth_service`, migration `0006`, `AuthContext`, `AccountSecurityPanel` |

The rest was user-directed; its docs are in `docs/superpowers/{specs,plans}/`:

| Work | Doc name | Key modules |
| :--- | :--- | :--- |
| Polish group 1 | `2026-12-07-polish-group1` | `core/rate_limit`, `core/exceptions`, `frontend/nginx.conf.template`, `scripts/nginxConf.ts`, `vite/siteMeta.ts` |
| pt-BR UI | `2026-12-07-ui-pt-br` | `frontend/src/i18n/*`, `LanguageSwitch`, `describeError` |
| API warm-up | `2026-12-09-api-warmup` | `services/warmUpApi.ts`: one `GET /api/v1/health` per page load, because a cold start takes ~15 s |
| Night Ledger redesign | `2026-12-10-frontend-review-fixes` | `useTheme`, `AuthModal`, `SlideOver`, `WorkspaceOutline`, `i18n/localizeRules.ts` |
| Resource limits | `2026-12-22-resource-limits` | `core/body_guard`, `workbook_guard`, `schemas/text` |
| Load and concurrency tests | `2026-12-22-load-and-integration-tests` | `scripts/load_test.py`, `backend/load/`, `test_concurrency.py` |
| Daily Vertex AI ceiling | `2026-12-22-vertex-daily-ceiling` | `vertex_usage_service`, migration `0005` |
| Abuse and cost limits | `2026-12-22-abuse-and-cost-limits` | `core/rate_limit`, `cd.yml`, `frontend/nginx.conf.template` |
| Standard-account retention | `2026-12-22-standard-account-retention` | `maintenance_service` |
| READMEs and API descriptions | `2026-12-23-readme-and-openapi` | `core/openapi_docs.py`, `scripts/sync_openapi_docs.py` |
| Session notices and drawer | `2026-12-24-session-notices-and-drawer` | `AuthContext.sessionEnd`, `AccountSecurityPanel`, `SlideOver` |
| Session follow-ups | `2026-12-24-session-followups` | `useAttempt`, `useDialogFocus`, `LoginPage` |
| Structured references and Excel errors | `2026-12-24-structured-refs-and-excel-errors` | `file_validator._FORMULA_SPANS`, `statistical_engine.EXCEL_ERROR_VALUES` |
| Polls during a large export | `2026-12-24-export-stalls` | `main.THREAD_SWITCH_INTERVAL_SECONDS`, `demo_seed._building_samples`, `load/limits.json` |
| Row number of the sheet | `2026-12-24-physical-row-index` | `statistical_engine._Table.row_numbers`, migration `0007`, `excel_exporter._write_data` |
| google-genai 3 | `2026-12-24-google-genai-3` | `executive_report_service._is_transient`, `tests/unit/test_vertex_sdk.py` |
| Brazilian ledgers | `2026-12-24-brazilian-ledgers` | `statistical_engine._decimal_marks`, `PARTY_TOKENS`, `PORTUGUESE_MONETARY_TOKENS` |
| AI text in the reader's language | `2026-12-24-ai-language` | `services/prose_guard`, `audit_service.REPORT_COLUMNS`, migration `0008`, `localizeRules.batchTextLang` |
| A storage failure says so | `2026-12-26-storage-unavailable` | `storage_service.storage_unavailable`, `_failures_as_os_error`, `excel_exporter._stored_export` |
| Share image | `2026-12-26-share-image` | `docs/share-image/share-image.html` (the source of `og-image.png`; render it again when the look changes) |

**Production** (GCP project `quantis-cloud-jvf`, `us-central1`). API `https://quantis-api-23zbepah7a-uc.a.run.app` (repository variable `API_BASE_URL`); site `https://quantis-web-1025217367368.us-central1.run.app` (`SITE_URL`).
- **Vertex AI**: on (`VERTEX_AI_ENABLED=true`), `gemini-4-hydrogen` at `GCP_LOCATION=global`, 35 s timeout, 8,192 output tokens. `VERTEX_DAILY_ATTEMPT_LIMIT=15` on the service, by the user's decision (the code default is 30; 0 stops the model). Gemini 4 gets `ThinkingConfig(thinking_level=LOW)`; Flash models `thinking_budget=0`.
- **Database**: `DATABASE_URL` reads the secret `quantis-migration-database-url` (Neon's direct host, not the pooler).
- **Scheduler**: `quantis-maintenance-sweep` (`0 * * * *`, OIDC as `quantis-api-runner@quantis-cloud-jvf.iam.gserviceaccount.com`) calls `POST /api/v1/internal/maintenance/sweep`.
- **IAM**: `quantis-api-runner` holds two roles on itself only: `iam.serviceAccountUser` (without it Cloud Tasks answers 403 and every upload ends FAILED "could not be queued") and `iam.serviceAccountTokenCreator` (V4 signed URLs). `quantis-deployer` reads only the migration secret. `github-provider` accepts only this repository's `refs/heads/main`. `quantis-backend-sa` is unused and disabled.
- **Upload bucket**: public access prevention, 30-day lifecycle (Constitution VI) and 7 days of soft delete, by the user's decision.
- **GitHub**: private vulnerability reporting, secret scanning with push protection, and approval for workflow runs from outside contributors' forks. The social preview is uploaded by hand (Settings → Social preview) from `docs/share-image/github-social-preview.png`: after rendering it again, upload it again.
- **Candidate tags are public URLs** built from the commit SHA. `cd.yml` removes them after a failed deployment too; if one fails, check that `gcloud run services describe` shows no `tag`. An old one served outdated code on the production database for five weeks.

## 7. Domain Digest (verify against `specs/` before coding)
**Auth** (`/api/v1/auth/*`): `POST /register` 201 `UserResponse` (no tokens) · `/login` 200 `TokenResponse` · `/demo` 200 · `/refresh` 200 (rotates) · `/logout` 200 `MessageResponse` · `/logout-all` 200 `MessageResponse` · `/change-password` 200 `TokenResponse` · `GET /me`. Tokens travel in JSON bodies.
- Email `strip().lower()` everywhere. Password 8–128, ≥1 letter and ≥1 digit (`^(?=.*[A-Za-z])(?=.*\d).{8,128}$`, needs `regex_engine="python-re"`). `hashed_password` never leaves the service layer.
- Access claims: `sub`, `email`, `is_demo`, `iat`, `exp`, `jti`, `type="access"`, `ver` (= `users.token_version`; absent counts as 0; a mismatch is 401 `AUTH_TOKEN_REVOKED`). Refresh valid iff `revoked_at IS NULL and now < expires_at`; rotation revokes and inserts in one transaction under `SELECT ... FOR UPDATE`. Logout of an already-revoked token is 200 (idempotent, first `revoked_at` kept); only an unknown token is 401.
- A sign-in starts a refresh token family (`family_id`) with an absolute end (`session_expires_at`, `MAX_SESSION_LIFETIME_DAYS=30`; NULL on older rows = `created_at + 30 days`). Replaying a revoked token revokes its whole family, with no grace period for simultaneous use.
- `/logout-all` and `/change-password` add 1 to `token_version` and revoke every refresh token; the change then issues a new pair for the caller. A wrong current password (`AUTH_INVALID_CREDENTIALS`) and a demo account (`AUTH_DEMO_FORBIDDEN`) are 403, never 401, so clients do not try to renew.
- **Lock order: the user row (`_lock_user`), then token rows**, in whatever issues or revokes tokens. Without it a refresh in flight outlives a revocation, or deadlocks with it. Read `hashed_password` before the lock: `populate_existing` refreshes the same object.
- Demo users: `demo-<uuid>@demo.quantis.local`, locked hash, hard TTL `created_at + 1h` (access `exp` and refresh `expires_at` capped to it), never allowed on `/login`. Login failures are non-enumerating (`AUTH_INVALID_CREDENTIALS`).
- Rate limits (in-memory `SlidingWindowRateLimiter`, `max_keys=10_000`, key `sha256(f"{network}:{JWT_SECRET_KEY}")`, where the network is the IPv4 address or the IPv6 `/64`, up to 2× burst across 2 instances accepted): `/demo` 10/h, `/register` 10/h, `/login` 10/min, `/refresh` 60/h, `/change-password` 5/h (after authentication), uploads 20/h, executive reports 10/h, exports 10/h (after authentication), batches 10/h; `/logout` and `/logout-all` have none on purpose (a refusal would leave a valid token behind); Argon2 semaphore wait 2 s → 429 `Retry-After: 5`. Client IP = `TRUSTED_PROXY_HOPS`-th entry from the right of `X-Forwarded-For` on Cloud Run; `ENV=local` uses the socket peer.
- Failed sign-ins per account (`login_account_rate_limiter`): 10 per 15 min from any network, then 429 before any query or password work. Only `AUTH_INVALID_CREDENTIALS` counts, a success resets it, and unknown and demo addresses are counted alike. Anyone who knows an address can keep it blocked by failing again as attempts free up.
- Security events: `emit_security_event` (`core/audit_log.py`) writes one JSON line per sign-in outcome and per 429 of a limiter to `app.security`. Never an e-mail, IP, password or token: only `user_id` and the first 16 characters of the limiters' digests (`client_key`, `account_key`). `AppError.log_user_id` reaches the log, never the response.

**Audits**: visibility is own jobs plus `is_sample` rows for demo users; anything else is 404 `AUDIT_JOB_NOT_FOUND`. Caps (standard / demo): 100,000 / 25,000 rows, 100 / 50 columns, 250,000 / 62,500 physical rows. No formula is ever written to an export: risky text is `'`-prefixed with `data_type="s"`. Formula payloads are withheld from prompts (`[formula payload withheld: N characters]`). Signed export URLs last 60 s.

**Row numbers**: a finding's `row_index`, its texts and its `details` say the row of the sheet as Excel numbers it, so the header and the blank rows count (a CSV record is one row). Row counts and ratios are about data rows only. Inside the engine rows are positions in `_Table.rows`: take the number from `table.row_numbers` when a finding is made. `audit_jobs.row_index_basis` (internal) says which numbering a job has: only `_complete` and `demo_seed.py` write `PHYSICAL`, and the defaults stay `DATA_ROW`, the numbering of jobs from before migration `0007`, which the export still reads. In batches `row_index` is the position in the submitted list.

**The first terminal state wins** (`domain.md` §2.9 item 5): workers, the sweep and dispatch-failure handlers write only from the state they expect, and an upload is deleted only once its job is FAILED or gone.

**The file storage may be down** (`domain.md` §2.3, §2.6): a request that cannot go on without it answers 503 `STORAGE_UNAVAILABLE` and saves nothing. An export answers with the workbook's bytes whenever it can get them, and a source that cannot be read is never treated as a missing one: the workbook without its data sheet would stay in the cache.

**Retention**: the hourly sweep deletes demo users after 2 h, and finished standard-account work by age, per account, then in all (`STANDARD_DATA_RETENTION_DAYS`, `MAX_*_PER_USER`, `MAX_STANDARD_*_TOTAL`). The sign-up copy (`register.retention`) quotes the first two bounds; `test_config.py` compares them with the defaults, not with what production sets.

**LLM output**: model prose is never trusted with numbers. `_validate_prose_numerals` (reports) and `_validate_batch_prose_numerals` (batches) refuse any figure not in the deterministic allow-list (`ground_truth_figures` / `batch_ground_truth_figures`) and fall back to the deterministic result. Counts, severities, exposure and scores always come from Python; the model's batch score is floored at the deterministic one. The project has a daily ceiling of model attempts, counted in `vertex_daily_usage` (§2.10); past it, the deterministic engine writes. A fallback never replaces a saved AI report that still validates, and a shared sample keeps its AI report under `force=true` (§2.5).

**Language of the AI's text** (`language`, `en` or `pt-BR`): an audit has one saved report per language, each in its own column, and every rule above holds for each by itself. Only the English one enters the export, dates `executive_report_generated_at` and makes a cached workbook stale. A batch is written once, in the language it was submitted in. The rules engine writes English only, so a fallback always says `en`, and the page translates it. The guard reads each text in the number format of its language and refuses the other's.

## 8. Gotchas & Open Items

### Environment (Windows host)
- Primary shell is PowerShell 5.1 (`;`, not `&&`). Spec Kit scripts: `.specify/scripts/powershell/`.
- **Smart App Control** blocks `uv venv` launchers (os error 4551), compiled mypy and gRPC's `cygrpc`. The `.venv` was built with `& "$env:APPDATA\uv\python\cpython-3.12-windows-x86_64-none\python.exe" -m venv --copies --without-pip .venv` and `uv pip install --python .venv\Scripts\python.exe -e "backend[dev]"`; mypy was reinstalled with `--no-binary mypy`.
- Use `127.0.0.1`, never `localhost`, for the database and API calls: Compose binds IPv4 only and Windows tries `::1` first (~2 s per asyncpg/httpx connection). Browser origin stays `http://localhost:5173`.
- No `.env` exists; export the variables by hand (§5). In-memory rate limiters need a uvicorn restart between repeated manual runs.
- Stop dev servers by PID: `Get-CimInstance Win32_Process | Where CommandLine -match 'uvicorn app.main|vite'` then `Stop-Process`. `Get-NetTCPConnection` returns nothing here, so a stale uvicorn can hide on :8000.
- OneDrive marks `.venv` folders read-only, so upgrading a package can stop halfway ("Acesso negado", os error 5) and leave empty `*.dist-info` folders: clear them with `attrib -R`, delete them, then `uv pip install --reinstall-package <name>` with `UV_LINK_MODE=copy`. A leftover package folder with only `__pycache__` in it still imports as an empty package: delete it. `git worktree remove` can leave a read-only folder in `.git/worktrees` the same way.
- **gcloud**: the default project is another one — always pass `--project=quantis-cloud-jvf`. Auto mode refuses the builder's own cloud and IAM commands: give the user the exact `! gcloud ...` line to run.
- Production API calls by script: Cloud Run rejects a bodiless POST without `Content-Length` (send `content=b""`); list endpoints wrap results in `items`.

### Test harness
- `tests/conftest.py` recreates `quantis_test` per run; each test runs in an outer transaction rolled back at teardown (`join_transaction_mode="create_savepoint"`), so services may `commit()`. Fixtures: `db_session`, `app`, `client`. `db_session` also patches `get_sessionmaker` in `audit_service`, `batch_anomaly_service` and `vertex_usage_service`.
- `app.security` does not propagate: read its events with `SecurityLog.capture()` (`tests/utils.py`), not `caplog`.
- Races need real connections: `committed_db` (conftest) commits and truncates every table afterwards; `live_app` (`test_concurrency.py`) runs the app on its own pool. Hold a worker mid-job with `HeldCall`.
- Two pytest processes that use `db_session` at once need a `TEST_DATABASE_SUFFIX` each (every run drops and creates its test DB). `tests/unit` must stay DB-free.
- `conftest.py` sets `ENV`/`DATABASE_URL`/`JWT_SECRET_KEY` at import, since `app.main` builds `app` on import. `get_settings()`, `get_engine()`, `get_sessionmaker()` are `lru_cache`d — `cache_clear()` after changing env.
- httpx's ASGI transport returns after background tasks finish; use `paused_worker` to inspect a PENDING job.
- `CORS_ORIGINS` is a JSON array in the environment.
- Alembic's `compare_metadata` ignores CHECKs; `test_migration_check_constraints_match_the_models` covers them. Keep migration CHECK text in sync with `sql_in(...)`.
- Known flake: FAILED-job tests in `test_audit_endpoints.py` that expect an empty upload dir fail ~1 in 6 runs because something external (likely antivirus) creates `<UUID>.CSV.tmp`. Re-run the module.
- Demo sample ids are `uuid5(NAMESPACE, f"v{SAMPLE_SEED_VERSION}:{name}")`. When the pinned `sample_fingerprint()` test fails, bump the version and re-pin.

### Code gotchas
- Pydantic: in `Annotated[str, ...]` put `Field(pattern=..., max_length=...)` before a `BeforeValidator`, or the pattern drops out of the JSON schema (breaks parity).
- `User` and `RefreshToken` have no `relationship()`: flush the parent before adding the child.
- `TransactionBatchEvaluation.anomalies` must be loaded with `selectinload`.
- Long work releases the DB connection first (commit), then runs in `worker_slot()` / `report_worker_slot()` + `asyncio.to_thread`. Keep that pattern.
- The app's lifespan sets a 0.5 ms thread switch interval: with Python's 5 ms, pure-Python work in a thread made other users' polls wait for seconds. The load run fails if that comes back.
- `functools.cache` lets simultaneous first calls each do the work. Around anything slow that runs in threads, add a lock, as `_sample_rows` does.
- Every call to the model needs a permit: pass `vertex_permit(settings)`, made on the event loop, to the advisor that runs in the worker thread. An advisor without one is not limited (only `scripts/vertex_smoke_test.py` does that).
- Cloud Tasks are named (`audit-job-{id}`, `batch-eval-{id}`), so a repeated dispatch gets `AlreadyExists`, which counts as success. Their `dispatch_deadline` (600 s) matches the API's `--timeout=600` in `cd.yml`: change both.
- The text of a cell is a number only in the format of its column: inside the engine read it with `_to_number(cell, mark)`, the mark from `_decimal_marks`. Outside it, read an outlier's `details["value"]`, never its `observed_value` (`1.500` may be 1500).
- In an .xlsx formula, a `[` that `_FORMULA_SPANS` does not recognise is a link to another workbook, so CRITICAL. A new harmless form goes into that pattern, next to the lookalikes in `test_a_bracket_that_may_leave_the_workbook_is_dangerous`; never loosen the check itself.
- The advisors retry the timeouts of the SDK's own HTTP client (`httpx2` since google-genai 3), and the SDK must not retry by itself: a permit pays for one request. `test_vertex_sdk.py` checks both on the real client; the other tests raise the errors by hand and would not notice.
- `prose_guard` has one table of patterns per language: a new pattern goes into both, and a figure it cannot read must be refused (NaN), never skipped. After changing it or a prompt, run `scripts/vertex_smoke_test.py` in both languages.
- A storage provider raises `FileNotFoundError` for a missing object and `OSError` for any other failure, and callers handle only those two. An outage ends in the GCS client's `RetryError`, which is not a `GoogleAPICallError`: check new calls in `test_gcs_failures.py`, on the real client, and give them `_limits()`, because the client's own 120 s is as long as the page waits.
- Vertex SDK imports stay lazy; services never import `task_dispatcher` (dispatch belongs in endpoints).
- Gemini 4 ignores `temperature`/`top_p`/`top_k`; determinism comes from reconciliation and the numeral guard.
- pt-BR prose: the UI translates only rules-engine sentences, never the model's: all of a fallback, and those left in an AI text whose `language` is `pt-BR`. `localizeRules.ts` matches the backend's English wording. `test_rules_prose_fixture.py` pins that wording in `frontend/tests/fixtures/rulesEngineProse.json`; after changing any rules-engine sentence, regenerate it (`UPDATE_RULES_PROSE_FIXTURE=1`) and teach `localizeRules.ts` the new text until `localizeRulesFixture.test.ts` passes.
- Frontend: call authenticated APIs through `authorizedRequest` (renews once on 401; `AUTH_TOKEN_REVOKED` ends the session, unless a password change in flight is about to bring new tokens). Whatever replaces the tokens awaits `tokensSettled()` first. Whatever ends a session because the server refused it goes through `endRefusedSession`, so the landing page can say why. An action whose outcome must outlive its panel is a `useAttempt` held by the page; a modal dialog gets its focus and keys from `useDialogFocus`. Only a 4xx proves that a password change did not happen; any other failure is `password_change_unconfirmed`. Tokens live in memory only. Outside `I18nProvider`, `useI18n()` is English; `ptBR.ts` is typed `Messages`, so a missing key fails `tsc`.

### Maintenance
- A new `*_RATE_LIMIT_PER_*` setting must also be raised in `load_test.RAISED_BUDGETS` (a test counts them): the load run has one address.
- `grafana/k6` is pinned in `scripts/load_test.py`; Dependabot does not see it. A scenario must touch every counter in `load_report.COUNTERS`: k6 omits unused metrics, and a missing one fails the run.
- After backend dependency changes run `uv lock` in `backend/` and commit `uv.lock` (Docker uses `uv sync --frozen --no-dev`). Tests keep `google-cloud-aiplatform` and `pandas` out of it: nothing needs them, and they only grew the image. `_PANDAS_PLACEHOLDER` and `NA_TOKENS` describe uploaded files and stay.
- Keep the `ruff==` pin in `pyproject.toml` equal to the ruff rev in `.pre-commit-config.yaml` (tested). Dependabot moves only the first, so its Python group fails CI whenever ruff is in it: take its lock file into a branch and move the second by hand.
- `tests/unit/test_cicd_workflows.py` pins the workflows and the Dependabot rules (monthly, at most 2 pull requests per ecosystem). Actions are written as `owner/action@<commit> # vX.Y.Z`, one commit per action, on a Node 24 major or later. `cd.yml` states every flag that bounds the cost.
- Dependabot skips SQLAlchemy ≥ 2.1, openpyxl ≥ 3.2, google-genai ≥ 4, Python images ≥ 3.13, Node image majors, and the majors of TypeScript, React, jest-dom and `@types/node` (it follows the Node runtime: 22 in CI, 24 in the build image).
- The frontend CSP is rendered from `VITE_API_BASE_URL`'s origin at Docker build time.
- `README.md` and `README.pt-BR.md` keep the same structure; change both.
- The owner's profile READMEs (repository `Jos3Vitor34/Jos3Vitor34`, `main`) show `02-spreadsheet-audit-{en,pt}.png` and `03-benford-analysis-{en,pt}.png` from `docs/screenshots/` on `main` and quote the test counts: renaming those files breaks the profile page, and no test here notices.

### Backlog (triaged by `agy`; source: `GEMINI.md` §6)
None of these has a `tasks.md`: each needs a design and plan (user-directed) or tasks from `agy` before building.
- **Needs a spec from `agy`**: Benford on the first two digits (three other audit rules were measured and dropped on 2026-12-23, numbers in the README design doc).
- **Accepted / won't fix**: Neon direct host until ~4 instances (then a runtime secret on `-pooler` with `statement_cache_size=0`); in-memory tokens (a reload signs out, by design); demo cold start > 3 s; no `LOCAL_UPLOAD_DIR` ownership check (dev only); batch formula check on description/counterparty only; the 10-character date fallback for non-ISO timestamps; older `tasks.md` files that still name `gemini-2.5-flash`.
- **Numeral guard limits accepted with feature 006**: `120m` after a standard horizon is minutes, but any other bare `25m` is checked as `25`; no pattern reads a figure right after `word-` (`FY2026-250,000`).

## 9. Operational Guidelines
1. **Docs first**: query Context7 (`resolve-library-id` → `query-docs`) before writing FastAPI, Pydantic, SQLAlchemy, React/TS/Tailwind or GCP code. If it is unavailable, say so and use official docs.
2. **Skills**: `test-driven-development` for every implementation task; `systematic-debugging` for unexpected failures; `requesting-code-review` before declaring a phase done; `frontend-design` for UI; Spec Kit skills (`speckit-analyze`, `speckit-converge`, …) for spec consistency. Spec-level changes go back to `agy`.
3. **Before every commit**: run the §5 gates for the area touched; never commit `.env` or secrets; never bypass pre-commit hooks.
4. **Don't start the next phase** until the current checkpoint passes.
5. **Keep this file short and current**: when work lands, add one row to §6 and remove what it resolved from §8. Write down rules and decisions that still apply; what each pull request did stays in git.
