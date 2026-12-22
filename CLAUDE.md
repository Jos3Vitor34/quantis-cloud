# CLAUDE.md — Quantis Cloud Execution Protocol

> Last synced: 2026-12-22 (features 001–006, polish group 1, the pt-BR UI and the Night Ledger redesign are merged and in production, and the repository is public; see §6). If this file disagrees with the code, the code and `specs/` win — then fix this file. Phase-by-phase history lives in git (`git log`, PRs #1–#34) and in each feature's `specs/` folder, not here.

## 1. Role & Hierarchy
- **Builder** (Claude Code): Senior Implementation Engineer under the **Superpowers framework** (rigorous TDD, atomic commits, subagents only when asked).
- **Architect & Spec Owner**: Antigravity Gemini (`agy`). Owns `specs/`, data models, GCP IAM, AI prompts and security reviews (Constitution Principle IV). `agy` signs off phases and syncs `GEMINI.md`.
- **Language**: 100% English for code, schemas, tests, commits and comments. User-facing pt-BR UI copy (`frontend/src/i18n/ptBR.ts`) is product content. Talk to the user in Portuguese.
- **Boundary**: implement strictly against `specs/`. If a spec is ambiguous, contradictory or wrong, stop and report it to the user (§8) — never silently edit `specs/` or guess. The builder's only expected `specs/` edit is ticking `[x]` in `tasks.md`.
- **User-directed work** without a `tasks.md` (e.g. polish, pt-BR) gets a design doc in `docs/superpowers/specs/` and a plan in `docs/superpowers/plans/`.

## 2. Sources of Truth
| What | Where |
| :--- | :--- |
| Governance | `.specify/memory/constitution.md` (v2.0.0) |
| Domain invariants | `specs/domain.md` |
| API contract (canonical) | `specs/openapi.yaml` — 19 operations, 18 error codes |
| Feature design docs | `specs/00N-*/{spec,plan,research,data-model,quickstart}.md`, `tasks.md`, `contracts/openapi.yaml` |
| Architect view | `GEMINI.md` (parts may lag; code + specs win) |

Per-feature contract copies and the tests that police them:
- 005 copy = canonical, byte-identical (`test_operational_hardening_openapi.py`, also whole-API parity + live sweep/signed-export checks).
- 004 copy = canonical before 005, with all of its error codes (`test_batch_anomaly_openapi.py`).
- 003 copy = exact 001+002+003 subset, except the export that 005 superseded (`test_executive_reporting_openapi.py`).
- 002 copy = exact 001+002 subset (`test_audits_openapi.py`); 001 copy = exact `/auth/*` subset (`test_auth_openapi.py`).
- Parity compares structure, not prose, `servers`, top-level `tags` or `info.contact`. `normalize_schema` (`tests/contract/openapi_helpers.py`) drops FastAPI's `format: binary` when `contentMediaType` is present (FastAPI ≥ 0.165).

## 3. Core Technical Invariants
- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0 async (`AsyncSession`, `Mapped[...]`, `asyncpg`; `<2.1`), Alembic, Pydantic v2 (`.model_dump()`, never `.dict()`), `pydantic-settings`, PyJWT, httpx, pandas/numpy/openpyxl, `google-genai`, `google-cloud-{storage,tasks}`.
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
- `pytest -v` (needs `docker compose up -d postgres`; ~90 s for ~2,860 tests, 1 POSIX-only skip; coverage floor `fail_under = 93`)
- `ruff check .` · `ruff format --check .` · `mypy app tests`

Frontend (from `frontend/`): `npm run lint` · `npx tsc --noEmit` · `npx vitest run` (~545 tests) · `npm run test:e2e` (Playwright, see below).

Local stack: `docker compose up -d postgres`; then from `backend/` with `ENV=local`, `DATABASE_URL=postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis` and a random `JWT_SECRET_KEY`: `alembic upgrade head` and `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`; `npm run dev` on `:5173`. Open the app at `http://localhost:5173` (the only default `CORS_ORIGINS`). Install the hook once per clone: `uvx pre-commit install`. Scenarios: each feature's `quickstart.md`.

E2E (`frontend/e2e/demo.spec.ts`): health warm-up on load → demo sign-in → Q3 sample audit (14 findings, 9 Benford bars) → wire batch meter (92.55) → no horizontal scroll at 390 px → Portuguese switch + reload → sign out. `e2e/fixtures.ts` fails on any console error, page error or CSP violation. Locally: Postgres + migrated DB, uvicorn on `127.0.0.1:8000`, the nginx image built with `VITE_API_BASE_URL=http://127.0.0.1:8000` run as `docker run -d -p 5173:8080 <image>`, then `npm run test:e2e`.

Load run (`backend/`, ~3 min, only Docker and Python): `docker build -t quantis-api .` then `python -m scripts.load_test --image quantis-api [--phases steady|heavy|saturation]`. Three k6 phases against one 1 GiB / 1 CPU API container; `load/limits.json` holds targets (warn) and ceilings (fail), `scripts/load_report.py` is the only judge. CI job `load`: always on `main`, on PRs only when `backend/`, `sample_data/` or `ci.yml` changed (`scripts/load_changes.py`).

Browser checks: the Playwright MCP needs Chrome, which is not installed. Use `playwright-core` (from the MCP's npx cache) with `channel: "msedge"`. Check accessibility-tree roles/names, tab order, `ErrorResponse` rendering, and no horizontal scroll at 390 px.

## 6. Current State (2026-12-22)
Features 001–006 and the polish work are on `main` and deployed (006: 15/15 tasks, signed off by `agy`, merged in PR #32 on 2026-12-08; `domain.md` updated for the Benford monetary exemption). Dependabot #19 (`google-genai` 3.7) and #26 (`@types/node` 26) were closed unmerged on 2026-12-08 (see §8).

| Feature | Spec folder | What it delivers | Key modules |
| :--- | :--- | :--- | :--- |
| 001 Auth & demo | `001-auth-and-demo-session` | register/login/demo/refresh/logout/me; 1 h demo users; rate limits | `auth_service`, `core/security`, `core/rate_limit`, `AuthContext` |
| 002 Spreadsheet audit | `002-spreadsheet-audit-engine` | CSV/XLSX upload, validation, async statistical audit (Benford, IQR, Modified Z, duplicates, missing, formula injection), two demo samples | `file_validator`, `statistical_engine`, `audit_service`, `demo_seed`, `core/body_guard`, `workbook_guard` |
| 003 Executive report & export | `003-executive-reporting-engine` | Vertex AI executive report with deterministic fallback + numeral guard; highlighted XLSX export; GCS + Cloud Tasks | `executive_report_service`, `excel_exporter`, `storage_service`, `task_dispatcher`, `endpoints/tasks` |
| 004 CI/CD & batch anomalies | `004-automated-cloud-delivery-anomaly-detection` | `ci.yml`/`cd.yml`, `/health`, transaction batch evaluation (rules → Vertex AI → reconciliation + numeral guard), two sample batches | `batch_anomaly_service`, `endpoints/batches`, `BatchAnomalyPanel` |
| 005 Operational hardening | `005-operational-hardening-and-lifecycle` | hourly maintenance sweep, signed-URL export as JSON, bounded sync batch slot (429), four 002 hardening items, migration-safety gate | `maintenance_service`, `endpoints/maintenance` |
| Polish group 1 (PR #7) | `docs/superpowers/*/2026-12-07-polish-group1*` | right-to-left `X-Forwarded-For` (`TRUSTED_PROXY_HOPS`), `AppError`, sweep log record, versioned sample ids, Dependabot, coverage floor, templated nginx CSP, OG tags, e2e job | `core/rate_limit`, `frontend/nginx.conf.template`, `scripts/nginxConf.ts`, `vite/siteMeta.ts` |
| pt-BR UI (PR #7) | `docs/superpowers/*/2026-12-07-ui-pt-br*` | EN/PT switch, locale detection, localized formatting, error wording at render time | `frontend/src/i18n/*`, `LanguageSwitch`, `describeError` |
| 006 Engine & tasks hardening (PR #32) | `006-engine-and-tasks-hardening` | Benford runs on monetary headers with entity/state tokens (`invoice_amount`, `amount_due`); numeral guard masks fiscal years, tier labels and standard horizons, scales spelled-out magnitudes, adds exact Benford shares, the batch clean count and the reconciled batch score; OIDC cert cache (max-age clamped 60–3600 s, one retry on rotation); named Cloud Tasks (`audit-job-{id}`, `batch-eval-{id}`, `AlreadyExists` = success) with `dispatch_deadline` 600 s; `cd.yml` deploys the API with `--timeout=600` | `statistical_engine`, `executive_report_service._prose_figures`, `batch_ground_truth_figures`, `task_dispatcher._CachedCertsRequest` |

Later PRs: #9–#22 Dependabot bumps (pandas 3.1, jsdom 31, checkout/setup-node v7, nginx 1.31…); #23 CI on PRs + push to `main` only, Dependabot limited to 2 PRs per ecosystem and pinned to the stack (no Python ≥ 3.13 image, Node image majors or TypeScript majors); #24 Dependabot also skips SQLAlchemy 2.1, React/react-dom/@types/react majors and jest-dom majors; #25 the Python group (FastAPI 0.165, ruff 0.17.6, …) plus the `format: binary` contract fix and the ruff lockstep test; #28 this file and `GEMINI.md` compacted, `agy`'s triage; Dependabot also skips `@types/node` majors (they follow the Node runtime: 22 in CI, 24 in the build image); `google-cloud-aiplatform` dropped (`agy`'s high item 1): the API image went from 1,055 MB to 832 MB, and `test_the_production_image_carries_no_vertex_ai_platform_sdk` keeps it out of `uv.lock` (PR #31). `agy` synced the 004 `plan.md` / `research.md` / `quickstart.md` on 2026-12-10 (the ticked `tasks.md` keeps its original wording). #32 feature 006. API warm-up (`docs/superpowers/*/2026-12-09-api-warmup*`): `main.tsx` fires one unauthenticated `GET /api/v1/health` per page load (`services/warmUpApi.ts`, never rejects), so the scaled-to-zero API (cold start measured at 14.9 s) starts while the visitor reads the landing page; the e2e tour checks the request. #34 (`agy`): Night Ledger redesign: themes, new faces, tabbed workspaces (module tabs; Risks / Benford / Findings tabs inside an audit), `AuthModal`, `SlideOver`, the `WorkspaceOutline` scroll-spy, and `i18n/localizeRules.ts` (pt-BR for rules-engine prose, flags and thresholds). Review fixes (`docs/superpowers/specs/2026-12-10-frontend-review-fixes-design.md`): model prose is never translated (`is_fallback`), the scroll-spy uses a reading line, `KeyFigure` wraps only at thousands separators, the READMEs lead with the demo GIF and verified numbers. Resource limits and input hardening (`docs/superpowers/*/2026-12-22-resource-limits*`): bounded request bodies and workbooks, NUL characters refused with a 422, any report `offset` accepted, nginx gzip, `dnspython`/`opentelemetry-api` fixes (PR #41). `agy`'s review of #41 (same design doc): cells out of order are audited and values with no place of their own make a workbook unreadable, one XML node budget per workbook, demo uploads capped as they arrive, forced OIDC certificate fetches at most once per 60 s (006 AC-3.2), the `413` in the contract, Constitution V v2.0.0. Load and concurrency tests (`docs/superpowers/*/2026-12-22-load-and-integration-tests*`): the `load` CI job, `test_concurrency.py`, and the rule they led to, **the first terminal state wins** (`domain.md` §2.9 item 5): workers, sweep and dispatch-failure handlers write only from the state they expect, and an upload is deleted only once its job is FAILED or gone. Public readiness (#44): `SECURITY.md`, `THIRD_PARTY_LICENSES`, monthly Dependabot. #45: `cd.yml` removes the candidate tags after a failed deployment too, the Python group (FastAPI 0.168, mypy 2.5, ruff 0.17.8). Daily Vertex AI ceiling (`docs/superpowers/*/2026-12-22-vertex-daily-ceiling*`, `domain.md` §2.10): 30 attempts per UTC day for the whole project, counted in `vertex_daily_usage` (migration `0005`), then the deterministic engine; a fallback never replaces a saved AI report, unless that report no longer validates (§2.5 item 4). PR #46, signed off by `agy` and live on 2026-12-22: a demo user's report came from `gemini-4-hydrogen` in 13 s with the ceiling on. #39: npm group (react-router 7.18.8, Vite 8.4.4, Playwright 1.66). #48: abuse and cost limits after `agy`'s security sweep (`docs/superpowers/specs/2026-12-22-abuse-and-cost-limits-design.md`): `/auth/refresh` 60/h and exports 10/h per IP, signed URLs last 60 s, a shared sample keeps its AI report under `force=true`, actions pinned to commits, `cd.yml` states every flag that bounds the cost.

**Production** (GCP project `quantis-cloud-jvf`; API `https://quantis-api-23zbepah7a-uc.a.run.app`, repository variable `API_BASE_URL`):
- `quantis-api` runs code defaults for Vertex AI: `gemini-4-hydrogen` at `GCP_LOCATION=global`, 35 s timeout, 8,192 output tokens, 15 attempts a day (`VERTEX_DAILY_ATTEMPT_LIMIT=15` on the service since 2026-12-22, by the user's decision; the code default is 30, 0 stops the model), with `VERTEX_AI_ENABLED` set to true. Gemini 4 models get `ThinkingConfig(thinking_level=LOW)`; Flash models `thinking_budget=0`.
- Cloud Scheduler `quantis-maintenance-sweep` (`0 * * * *`, OIDC as `quantis-api-runner@quantis-cloud-jvf.iam.gserviceaccount.com`) calls `POST /api/v1/internal/maintenance/sweep`.
- **2026-12-08**: the user granted `roles/iam.serviceAccountUser` to `quantis-api-runner` on itself (Cloud Tasks OIDC tasks failed with 403 `iam.serviceAccounts.actAs`, so every production upload ended FAILED "could not be queued"). Rechecked as a demo user: an upload of `sample_data/demo_ledger_anomalies.csv` reached COMPLETED with 12 findings, and a `sync=false` batch reached COMPLETED, `INTELLIGENT`, `gemini-4-hydrogen`, 38.6 MODERATE — the first live queued audit and the first live batch evaluation.
- `DATABASE_URL` on `quantis-api` reads `quantis-migration-database-url` (Neon direct host, not the pooler); `agy` keeps it until about 4 instances (§8).
- **2026-12-22, the repository went public** (commit history and Actions logs included). On GitHub: private vulnerability reporting, secret scanning with push protection, and approval for workflow runs from every outside contributor's fork. On GCP: `github-provider` accepts only this repository's `refs/heads/main`; `quantis-deployer` reads only the migration secret; `quantis-api-runner` has `serviceAccountTokenCreator` only on itself (V4 signed URLs); the unused `quantis-backend-sa` is disabled. Two CD runs, a demo upload and an export passed with these permissions.
- **2026-12-22, storage**: the upload bucket enforces public access prevention (signed URLs still work; the same URL without its signature gets a 403). Its lifecycle stays at 30 days (Constitution VI) with 7 days of soft delete, by the user's decision.
- **Candidate tags are public URLs** built from the commit SHA. One left by a CD run that failed on 2026-11-16 kept old code, with a spoofable rate limit, on the production database until 2026-12-22. After a failed deployment, check that `gcloud run services describe` shows no `tag`.
- **2026-12-09**: repository variable `SITE_URL` set to `https://quantis-web-1025217367368.us-central1.run.app`, the URL the READMEs and the repository homepage use (OG tags go live with the next CD run). Checked live: eleven `POST /auth/demo` from one client, each with a different spoofed `X-Forwarded-For`, gave ten 200s, then 429 `AUTH_DEMO_RATE_LIMITED` (`Retry-After: 3591`), so a spoofed header no longer resets the budget.

## 7. Domain Digest (verify against `specs/` before coding)
**Auth** (`/api/v1/auth/*`): `POST /register` 201 `UserResponse` (no tokens) · `/login` 200 `TokenResponse` · `/demo` 200 · `/refresh` 200 (rotates) · `/logout` 200 `MessageResponse` · `GET /me`. Tokens travel in JSON bodies.
- Email `strip().lower()` everywhere. Password 8–128, ≥1 letter and ≥1 digit (`^(?=.*[A-Za-z])(?=.*\d).{8,128}$`, needs `regex_engine="python-re"`). `hashed_password` never leaves the service layer.
- Access claims: `sub`, `email`, `is_demo`, `iat`, `exp`, `jti`, `type="access"`. Refresh valid iff `revoked_at IS NULL and now < expires_at`; rotation revokes and inserts in one transaction under `SELECT ... FOR UPDATE`. Logout of an already-revoked token is 200 (idempotent, first `revoked_at` kept); only an unknown token is 401.
- Demo users: `demo-<uuid>@demo.quantis.local`, locked hash, hard TTL `created_at + 1h` (access `exp` and refresh `expires_at` capped to it), never allowed on `/login`. Login failures are non-enumerating (`AUTH_INVALID_CREDENTIALS`).
- Rate limits (in-memory `SlidingWindowRateLimiter`, `max_keys=10_000`, key `sha256(f"{ip}:{JWT_SECRET_KEY}")`, up to 2× burst across 2 instances accepted): `/demo` 10/h, `/register` 10/h, `/login` 10/min, `/refresh` 60/h, uploads 20/h, executive reports 10/h, exports 10/h (after authentication), batches 10/h; `/logout` has none on purpose (a refusal would leave a valid token behind); Argon2 semaphore wait 2 s → 429 `Retry-After: 5`. Client IP = `TRUSTED_PROXY_HOPS`-th entry from the right of `X-Forwarded-For` on Cloud Run; `ENV=local` uses the socket peer.

**Audits**: visibility is own jobs plus `is_sample` rows for demo users; anything else is 404 `AUDIT_JOB_NOT_FOUND`. Caps (standard / demo): 100,000 / 25,000 rows, 100 / 50 columns, 250,000 / 62,500 physical rows. No formula is ever written to an export: risky text is `'`-prefixed with `data_type="s"`. Formula payloads are withheld from prompts (`[formula payload withheld: N characters]`).

**LLM output**: model prose is never trusted with numbers. `_validate_prose_numerals` (reports) and `_validate_batch_prose_numerals` (batches) refuse any figure not in the deterministic allow-list (`ground_truth_figures` / `batch_ground_truth_figures`) and fall back to the deterministic result. Counts, severities, exposure and scores always come from Python; the model's batch score is floored at the deterministic one.

## 8. Gotchas & Open Items

### Environment (Windows host)
- Primary shell is PowerShell 5.1 (`;`, not `&&`). Spec Kit scripts: `.specify/scripts/powershell/`.
- **Smart App Control** blocks `uv venv` launchers (os error 4551), compiled mypy and gRPC's `cygrpc`. The `.venv` was built with `& "$env:APPDATA\uv\python\cpython-3.12-windows-x86_64-none\python.exe" -m venv --copies --without-pip .venv` and `uv pip install --python .venv\Scripts\python.exe -e "backend[dev]"`; mypy was reinstalled with `--no-binary mypy`. `google.cloud.tasks_v2` now imports here.
- Use `127.0.0.1`, never `localhost`, for the database and API calls: Compose binds IPv4 only and Windows tries `::1` first (~2 s per asyncpg/httpx connection). Browser origin stays `http://localhost:5173`.
- No `.env` exists; export the variables by hand (§5). In-memory rate limiters need a uvicorn restart between repeated manual runs.
- Stop dev servers by PID: `Get-CimInstance Win32_Process | Where CommandLine -match 'uvicorn app.main|vite'` then `Stop-Process`. `Get-NetTCPConnection` returns nothing here, so a stale uvicorn can hide on :8000.
- OneDrive marks `.venv` folders read-only, so upgrading a package can stop halfway ("Acesso negado", os error 5) and leave empty `*.dist-info` folders: clear them with `attrib -R`, delete them, then `uv pip install --reinstall-package <name>` with `UV_LINK_MODE=copy`. An old version can also leave a package folder with only `__pycache__` in it, which still imports as an empty package (`opentelemetry/logs` broke FastAPI 0.168 here): delete it.
- **gcloud**: the default project is another one — always pass `--project=quantis-cloud-jvf`. Auto mode refuses the builder's own cloud and IAM commands: give the user the exact `! gcloud ...` line to run.
- Production API calls by script: Cloud Run rejects a bodiless POST without `Content-Length` (send `content=b""`); list endpoints wrap results in `items`.

### Test harness
- `tests/conftest.py` recreates `quantis_test` per run; each test runs in an outer transaction rolled back at teardown (`join_transaction_mode="create_savepoint"`), so services may `commit()`. Fixtures: `db_session`, `app`, `client`. `db_session` also patches `get_sessionmaker` in `audit_service`, `batch_anomaly_service` and `vertex_usage_service`.
- Races need real connections: `committed_db` (conftest) commits and truncates every table afterwards; `live_app` (`test_concurrency.py`) runs the app on its own pool. Hold a worker mid-job with `HeldCall`.
- Never run two pytest processes that use `db_session` at once (shared test DB). `tests/unit` must stay DB-free.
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
- Every call to the model needs a permit: pass `vertex_permit(settings)`, made on the event loop, to the advisor that runs in the worker thread. An advisor without one is not limited (only `scripts/vertex_smoke_test.py` does that).
- Vertex SDK imports stay lazy; services never import `task_dispatcher` (dispatch belongs in endpoints).
- Gemini 4 ignores `temperature`/`top_p`/`top_k`; determinism comes from reconciliation and the numeral guard.
- pt-BR rules prose: `localizeRules.ts` matches the backend's English wording. `test_rules_prose_fixture.py` pins that wording in `frontend/tests/fixtures/rulesEngineProse.json`; after changing any rules-engine sentence, regenerate it (`UPDATE_RULES_PROSE_FIXTURE=1`) and teach `localizeRules.ts` the new text until `localizeRulesFixture.test.ts` passes.
- Frontend: call authenticated APIs through `authorizedRequest` (renews once on 401). Tokens live in memory only. Outside `I18nProvider`, `useI18n()` is English; `ptBR.ts` is typed `Messages`, so a missing key fails `tsc`.

### Maintenance
- A new `*_RATE_LIMIT_PER_*` setting must also be raised in `load_test.RAISED_BUDGETS` (a test counts them): the load run has one address.
- `grafana/k6` is pinned in `scripts/load_test.py`; Dependabot does not see it. A scenario must touch every counter in `load_report.COUNTERS`: k6 omits unused metrics, and a missing one fails the run.
- After backend dependency changes run `uv lock` in `backend/` and commit `uv.lock` (Docker uses `uv sync --frozen --no-dev`).
- Keep the `ruff==` pin in `pyproject.toml` equal to the ruff rev in `.pre-commit-config.yaml` (`test_pre_commit_ruff_rev_is_the_ruff_pinned_for_ci`). Dependabot moves only the first, so its Python group fails CI whenever ruff is in it: take its lock file into a branch and move the second by hand.
- Workflows and Dependabot rules (monthly, at most 2 pull requests per ecosystem) are pinned by `tests/unit/test_cicd_workflows.py`; every action must be on its first Node 24 major or later, written as `owner/action@<commit> # vX.Y.Z` with one commit per action across both workflows.
- The frontend CSP is rendered from `VITE_API_BASE_URL`'s origin at Docker build time.

### Backlog triaged by `agy` (2026-12-08; source: `GEMINI.md` §6)
Signed off: polish group 1 + pt-BR UI; the pt-BR audit terminology (achado, anomalia, exposição financeira, valor atípico, Lei de Benford, lote, sinalizado); idempotent `/logout` (in `specs/openapi.yaml`). The three High items (polish group 2) are built as feature 006. None of the items below has a `tasks.md` yet: each needs a design/plan (user-directed) or tasks from `agy` before building.
- **Feature 006 trade-offs accepted by `agy` (2026-12-08)**: AC-2.6 supersedes ruling T026c for the reconciled batch score only (it is in [rules' score, 100]; the model's confidence still backs nothing); a lowercase `m` after a standard horizon (`120m`) is minutes, any other bare `25m` is checked as `25`; fixed `audit-job-`/`batch-eval-` task-id prefixes; the OIDC retry runs on any `ValueError` after a cache hit; a figure right after `word-` (`FY2026-250,000`) is read by no pattern (older parser gap).
- **Medium**: benign structured refs (`=SUM(Table1[Amount])`) not CRITICAL; Excel error literals (`#DIV/0!`, `#N/A`, `#VALUE!`) count as missing in type inference; `row_index` = physical sheet row; session-expired notice on a refused renewal; `Retry-After` < 60 s shown in seconds; refresh-token `family_id` (expand-only migration) to revoke the family on replay.
- **For `agy` (2026-12-22)**: a retention rule for the data of standard accounts; the sweep prunes only demo users (`domain.md` §2.9 item 2).
- **Low**: storage `OSError` → `AppError`; decimal-comma CSVs (needs a locale detector).
- **For `agy` (2026-12-10)**: AI-written reports and batch assessments are shown in the model's language (English), also in the pt-BR UI, since only rules-engine prose is translated client-side. Writing in the visitor's locale would mean a locale in the prompt and contract (Principle IV).
- **Found by the load run (2026-12-22, for the user and `agy`)**: while a 100,000-row export is being written, status polls of other users can stall for 1 to 3.4 s on the 1 CPU instance; during the audit p95 stays under 0.2 s. Cause, measured: the event loop waits up to the 5 ms switch interval each time it needs the GIL back from the pure-Python writer. `sys.setswitchinterval(0.0005)` removed the stalls (max 189 ms) at no cost to audit or export time; turning the garbage collector off did not, so streaming the grid row by row should not either (not tried). `agy` keeps the exporter as it is for the load-test PR; the interval is a candidate for its own change. No spec sets a time for it, so the load run shows it without judging it.
- **Accepted / won't fix**: Neon direct host until ~4 instances (then a runtime secret on `-pooler` with `statement_cache_size=0`); in-memory tokens (a reload signs out, by design); demo cold start > 3 s (softened by the page-load warm-up); no `LOCAL_UPLOAD_DIR` ownership check (dev only); batch formula check on description/counterparty only and the 10-character date fallback for non-ISO timestamps.
- Older `tasks.md` files still name `gemini-2.5-flash` (left as written, by the user's decision).

### google-genai 3.x (for `agy`; Dependabot #19 and #38 closed)
The backend stays on `google-genai` 1.75 (`<2`), and Dependabot no longer proposes 2 or later. 2.0.0 broke only the Interactions API, and 3.0.0's new default API version does not apply to `vertexai=True`. But 3.0.0 swaps the SDK's HTTP client for `httpx2`, and `_is_transient` (`executive_report_service.py`, shared by the batch advisor) retries only `httpx.TimeoutException`: a client-side timeout would skip the retry and fall back. The tests' fake client raises the old exception, so CI stays green. The upgrade needs a Red test with an `httpx2` timeout, the fix, and a live `scripts/vertex_smoke_test.py` run before merging.

## 9. Operational Guidelines
1. **Docs first**: query Context7 (`resolve-library-id` → `query-docs`) before writing FastAPI, Pydantic, SQLAlchemy, React/TS/Tailwind or GCP code. If it is unavailable, say so and use official docs.
2. **Skills**: `test-driven-development` for every implementation task; `systematic-debugging` for unexpected failures; `requesting-code-review` before declaring a phase done; `frontend-design` for UI; Spec Kit skills (`speckit-analyze`, `speckit-converge`, …) for spec consistency. Spec-level changes go back to `agy`.
3. **Before every commit**: run the §5 gates for the area touched; never commit `.env` or secrets; never bypass pre-commit hooks.
4. **Don't start the next phase** until the current checkpoint passes.
5. **Keep this file short and current**: update §6 when work lands and remove resolved items from §8. Record outcomes and decisions, not step-by-step history.
