# CLAUDE.md — Quantis Cloud Execution Protocol

> Last synced with repository state: 2026-12-07 (polish group 1 and the pt-BR interface on `feat/006-polish`, see §6; features 001–005 complete and APPROVED by `agy`, 005 on 2026-12-07; Feature 005 merged to `main` by PR #5 (`f65eecd`), deployed by CD, and its Cloud Scheduler sweep is live; the code default model is `gemini-4-hydrogen`, and production has used it since 2026-12-07 (PRs #3 and #4), see §6). If this file disagrees with the code, the code and `specs/` win — then fix this file.

## 1. Operating Role & Hierarchy
- **Role**: Senior Implementation Engineer & Code Builder (Phase 1–6 implementations) operating under the **Superpowers framework** (sub-agent execution, rigorous TDD, atomic commits).
- **Architect & Spec Owner**: Antigravity Gemini (`agy`). It owns `specs/`, DB models design, GCP IAM, AI prompts and security reviews (Constitution Principle IV).
- **Language Mandate**: 100% English for all code, schemas, tests, commits, and comments.
- **Boundary**: Implement strictly against `specs/`. If a spec is ambiguous, contradictory, or wrong, stop and report it to the user (see §8) instead of silently editing `specs/` or guessing. The only edit to `specs/` expected from the builder is ticking `[x]` in `tasks.md`.

## 2. Canonical Contracts & Sources of Truth
- System Context: `GEMINI.md` (architect's view; parts are stale — see §8)
- Governance: `.specify/memory/constitution.md` (v1.0.0, ratified 2026-10-24)
- Domain Invariants: `specs/domain.md`
- API Contracts: `specs/openapi.yaml` is canonical. `specs/001-auth-and-demo-session/contracts/openapi.yaml` is its exact `/api/v1/auth/*` subset (its `ErrorResponse.error_code` enum lists only the auth codes); `tests/contract/test_auth_openapi.py` enforces that. The 002 contract copy is byte-identical to the canonical spec (checked by T040).
- Active Tasks: `specs/005-operational-hardening-and-lifecycle/tasks.md` (features 001–004 are complete; 005 has every task ticked: T001–T020). The 005 contract copy is byte-identical to the canonical spec (19 operations, 17 error codes; `test_operational_hardening_openapi.py`). The 004 copy is the canonical spec before feature 005 (`test_batch_anomaly_openapi.py`), the 003 copy its exact 001 + 002 + 003 subset apart from the export Feature 005 superseded (`test_executive_reporting_openapi.py`), and the 002 copy its exact 001 + 002 subset (`test_audits_openapi.py`).
- Feature 004 design docs (all in `specs/004-automated-cloud-delivery-anomaly-detection/`): `spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/openapi.yaml`.
- Feature design docs (all in `specs/001-auth-and-demo-session/`): `spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `checklists/requirements.md`

## 3. Core Technical Invariants
- **Backend Stack**: Python 3.12, FastAPI, SQLAlchemy 2.0 (`AsyncSession`, declarative `Mapped[...]`, `asyncpg`), Alembic, Pydantic v2 (strictly `.model_dump()`, never v1 `.dict()`), `pydantic-settings`, `PyJWT`, `httpx`.
- **Frontend Stack**: React 18+, TypeScript 5.x (`strict: true`, no `any`), Vite, Tailwind CSS, React Router, Vitest + React Testing Library.
- **Security & Cryptography**: Passwords hashed exclusively with Argon2id (`pwdlib[argon2]`, `time_cost=3`, `memory_cost=65536`, `parallelism=4`). HS256 JWT (15m TTL) paired with opaque 384-bit refresh tokens (`secrets.token_urlsafe(48)`) stored as SHA-256 hex digests (`token_hash`) with single-use rotation. No hardcoded secrets (`.env` git-ignored, `.env.example` versioned, prod secrets from Secret Manager). Pre-commit must run `gitleaks` + `ruff`.
- **FinOps Constraints**: Scale-to-zero Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`), total spend < $10/month. Forbidden: Cloud SQL, Memorystore/Redis, Global HTTP LB, Cloud Armor. DB is PostgreSQL 16+ (Neon in prod, Docker Compose locally).
- **Environment abstraction**: `ENV=local` → local `/tmp/uploads` + FastAPI `BackgroundTasks`; `ENV=production` → GCS Signed URLs v4 + Cloud Tasks (OIDC). Not needed until post-001 features.

## 4. Development Workflow (Spec Kit Ingestion & Superpowers TDD)

1. **Spec Ingestion (Read-Only)**:
   - Always load the target task from the active feature's `tasks.md` (see §2) and read the corresponding section in `plan.md` / `contracts/openapi.yaml`.
   - Treat specs as read-only. Never rewrite schemas or business requirements; if a gap is found, follow §8 protocol.
2. **Superpowers TDD Workflow (Strict Red-Green-Refactor)**:
   - **Test-First (Red)**: Write unit, contract, or integration tests (`pytest` / `vitest`) strictly reflecting the spec acceptance criteria. Execute the test and verify it fails with the expected assertion error.
   - **Minimal Code (Green)**: Write only the minimal production logic in `backend/app/` or `frontend/src/` needed to make the test pass. For any UI implementation in `frontend/src/`, activate `/plugin install frontend-design@claude-plugins-official` to govern component aesthetics and accessibility. Verify green status immediately.
   - **Refactor & Quality Gate**: Clean up code structure, enforce typing, run `ruff`/`mypy`/`eslint`/`tsc`, and ensure no regressions occurred.
3. **Atomic Scope & Commits**:
   - Work strictly on one task at a time (or marked `[P]` batches).
   - Use Superpowers-style conventional commits referencing the task ID (e.g., `feat(auth): [T014] implement argon2id password hashing`).
4. **Task Tracking**: Mark completed tasks `[x]` in the active feature's `tasks.md` immediately after verification passes.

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

### End-to-End & Browser Verification (Playwright MCP)
- With the local stack running (`docker compose up -d postgres`, `uvicorn` on `:8000`, and Vite `npm run dev` on `:5173`):
  - Inspect accessibility and execute `quickstart.md` scenarios via Playwright MCP in Claude Code CLI.
  - Verify: zero horizontal scroll at 390px, correct input focus/tab order, and `ErrorResponse` envelope rendering under failure states.

## 6. Current Project State (as of 2026-12-07)

**pt-BR interface (branch `feat/006-polish`; user-directed, no `tasks.md`; design `docs/superpowers/specs/2026-12-07-ui-pt-br-design.md`, plan `docs/superpowers/plans/2026-12-07-ui-pt-br.md`). Implemented 2026-12-07 (`8d3f76b`..`044fd72`), not yet merged or reviewed by `agy`.**
- `frontend/src/i18n/`: `en.ts` (the source of `Messages = typeof en`), `ptBR.ts` (`Messages`, so a missing key fails `tsc`), `messages.ts` (`Locale = "en" | "pt-BR"`), `locale.ts` (`detectLocale(stored, navigator.languages)`: a valid stored choice wins, else a `pt*` first language gives `pt-BR`; `localStorage["quantis.locale"]`, written only by the switch, storage errors swallowed), `format.ts` (`formattersFor(locale)`: count, decimal, amount, percent, currency, date (UTC), localDate, generatedAt; English reproduces the old `en-US` / `en-GB` output byte for byte; pt-BR shows `US$`), `I18nProvider.tsx` (mounted in `App`, mirrors `<html lang>`; outside a provider `useI18n()` is English, so isolated component tests are unchanged).
- `components/LanguageSwitch.tsx`: EN / PT segmented control (`role="group"` "Language"/"Idioma", `aria-pressed`, names "English" / "Português (Brasil)") on the sign-in, registration and workspace pages; the workspace header row wraps at 390 px.
- Errors are stored as data and worded at render time: `ApiError.kind` (`network`, `timeout`, `unexpected`, `malformed_export`, `session_ended`), `describeError(error, messages = en)` (pt words all 17 codes; a pt 422 adds "Detalhe:" and the server's English detail), keyed `FieldMessage`s in `validation/auth.ts`.
- Backend content (narratives, explanations, flags, sample and file names, `observed_value`) stays English, as does the example batch JSON.
- Tests: `i18nLocale`, `i18nFormat`, `I18nProvider`, `LanguageSwitch`, `describeErrorPtBR`, `AuthPagesPtBR`, `WorkspacePtBR`, `AuditDetailPtBR`, `BatchPanelPtBR`, `i18nCompleteness` (same keys, every leaf translated, no English sentinel in a Portuguese workspace render; mutation-checked), helpers in `tests/i18nTestUtils.tsx`; `tests/setup.ts` clears storage and `<html lang>`. The e2e journey switches to Portuguese at 390 px and reloads.
- Gates: 466 vitest tests (30 files; 382 before, none edited), eslint and tsc clean; e2e 1 passed against the rebuilt nginx image. The backend was not touched.

**Polish group 1 (branch `feat/006-polish` from `main` at `fa63cca`; user-directed, no `tasks.md`; design `docs/superpowers/specs/2026-12-07-polish-group1-design.md`, approved by `agy` before implementation with five notes; plan `docs/superpowers/plans/2026-12-07-polish-group1.md`). Implemented 2026-12-07 (`bcb3b64`..`d0e6a39`), not yet merged; `agy` does the final sign-off and syncs `GEMINI.md`.**
- **P1** `resolve_client_ip` reads `X-Forwarded-For` from the right: Cloud Run keeps the client's header and appends the observed address, so the old first-hop read let any client reset every rate limit. `TRUSTED_PROXY_HOPS` (default 1, 1–10; `.env.example`) counts the believable entries; blanks are dropped; fewer entries than hops → socket peer. `ENV=local` still ignores the header.
- **P7** `AuthError` is now `AppError` (`core/exceptions.py`, handler `handle_app_error`), no alias.
- **P4** the sweep logs one INFO record, `event="maintenance_sweep_completed"`, with the five counters as `extra` fields and `name=count` in the message.
- **P9** sample ids are `uuid5(NAMESPACE, f"v{SAMPLE_SEED_VERSION}:{name}")` (`demo_seed` and `batch_anomaly_service`, both version 1). `sample_fingerprint()` (SHA-256 of `_sample_rows()`, floats rounded to 9 places) is pinned in `test_demo_seed.py` / `test_batch_anomaly_service.py`: when it fails, bump the version and re-pin. Seeding deletes `is_sample` rows with other ids in the slow path only, in the inserts' transaction (a demo read with every sample present only SELECTs). The payables workbook is written through `ExcelWriter` with fixed document times (openpyxl's "now" stamp changed its size by a byte between runs).
- **P3/P6** `.github/dependabot.yml` (weekly; uv, npm, github-actions, docker ×2; minor+patch grouped; `open-pull-requests-limit: 5`) and `[tool.coverage.report] fail_under = 93` (coverage is 95.3%).
- **P2** `frontend/nginx.conf` is now `nginx.conf.template`; the Docker build stage runs `node scripts/nginxConf.ts` (Node type stripping) to put `new URL(VITE_API_BASE_URL).origin` (default `http://localhost:8000`) into the CSP's `connect-src`. CSP: `default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'` (React's chart bars and meters); `img-src 'self' data:; font-src 'self' data:` (Vite inlines small fonts); `frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'`; plus HSTS (1 year, subdomains). `@types/node` was added for build-time scripts.
- **P8** `index.html` has a `meta description`; `vite/siteMeta.ts` adds Open Graph/Twitter tags only when the build gets `VITE_SITE_URL` (CD passes the optional repository variable `SITE_URL`); `public/og-image.png` is a 1200×630 screenshot of the landing page.
- **P5** `frontend/e2e/demo.spec.ts` (Playwright Test, Chromium; `npm run test:e2e`): demo sign-in → Q3 sample audit (14 findings, Benford figure with 9 digit bars) → wire batch risk meter (92.55) → no horizontal scroll at 390 px → sign out. `e2e/fixtures.ts` fails a test on any console error, page error or CSP violation (mutation-checked: the policy without `data:` fonts fails the suite). CI job `e2e` runs it against the real nginx image (`VITE_API_BASE_URL=http://127.0.0.1:8000`, served on `localhost:5173`) and a background uvicorn, `VERTEX_AI_ENABLED=false`. Locally: Compose Postgres, `alembic upgrade head`, uvicorn on `127.0.0.1:8000` (`ENV=local`), `docker run -d -p 5173:8080` of that image, then `npm run test:e2e`.
- Gates: 2,471 backend tests pass against Compose Postgres (1 POSIX-only skip, ~79 s); ruff / format (104 files) / mypy (98 files) clean; 376 vitest tests (20 files), eslint and tsc clean; e2e 1 passed. Not yet run on GitHub (the new `e2e` job, Dependabot). After the deploy: set the repository variable `SITE_URL`, and check a spoofed `X-Forwarded-For` no longer resets `/demo`'s budget.

**Feature 005 (`specs/005-operational-hardening-and-lifecycle/`, branch `feat/005-operational-hardening-and-lifecycle` from `main` at `d1622b1`): all 20 tasks done (`13fdab6`..`351e74c`, after `agy`'s spec commit `9a65361`). **APPROVED by `agy` on 2026-12-07 (0 blockers, 20/20 tasks signed off); the five builder choices of §8 were ratified, and `agy` synced `specs/domain.md` (the `t="str"` detail) and `GEMINI.md` (`a192eab`). Merged to `main` by PR #5 (`f65eecd`; CI and CD green on GitHub, the first Linux run of the T017 protobuf test and the T018 migration gate) and in production. No reviewer subagent looked at Feature 005.**
- **T001** `Settings` + `.env.example`: `STALE_AUDIT_JOB_TIMEOUT_MINUTES` 30, `STALE_BATCH_EVALUATION_TIMEOUT_MINUTES` 15, `DEMO_USER_RETENTION_HOURS` 2, `REFRESH_TOKEN_RETENTION_DAYS` 7, `LOCAL_STORAGE_RETENTION_HOURS` 24 (all `gt=0`), `SYNC_BATCH_SLOT_TIMEOUT_SECONDS` 15.0.
- **T002/T003** `AuditExportSignedUrlResponse` (`schemas/audit.py`; `download_url` is a plain `str` with `format: uri`, so the signed URL is returned byte for byte) and `MaintenanceSweepResponse` (`schemas/maintenance.py`, five `ge=0` counters + `executed_at`, `extra="forbid"`); frontend type in `types/audit.ts`.
- **T004–T007** `services/maintenance_service.run_maintenance_sweep(session, storage, settings, *, now=None)`, served by `POST /api/v1/internal/maintenance/sweep` (`runMaintenanceSweep`, tag `maintenance`, guarded by `verify_cloud_tasks_oidc_token`, mounted after `tasks`). In order, each step committed on its own:
  1. audit jobs PENDING/PROCESSING with `updated_at` older than the cutoff → FAILED ("Audit job timed out and was marked failed by system recovery."), `completed_at`, then their upload deleted;
  2. batches QUEUED/RUNNING → FAILED (same wording for batches), `storage_key` cleared, then `{id}.batch.json` deleted;
  3. demo users older than the retention deleted (cascade: tokens, jobs, anomalies, batches, flagged rows), before the token step so their tokens are not counted twice; samples (no user) are never touched;
  4. refresh tokens whose `expires_at` or `revoked_at` is older than the retention deleted;
  5. `LocalStorageProvider` only: `*.part` files older than 1 h and app keys (`storage_service.is_storage_key`) older than `LOCAL_STORAGE_RETENTION_HOURS`, by mtime; no other file is touched. GCS relies on the bucket lifecycle rule.
  - A file that cannot be deleted is logged, never raised. Every step selects by a strict age cutoff, so a second sweep finds nothing.
- **T008/T009** a signing storage now answers `GET /audits/{job_id}/export` with `200 application/json` `AuditExportSignedUrlResponse` (`download_url`, `expires_at` in UTC, `filename`); no `Location`, `X-Export-Expires-At` or `Content-Disposition`. `SignedWorkbookUrl` gained `filename`. `ENV=local` still streams the workbook. The 307 is gone.
- **T010/T011** `downloadAuditExport`: a JSON reply clicks an `<a download>` to `download_url` (no second fetch, no object URL); a malformed body (or a non-http(s) URL) throws `ApiError(status, "The export could not be started. Please try again.")`; a binary reply keeps the blob flow. Tests in `frontend/tests/auditExport.test.ts`.
- **T012/T013** `report_worker_slot(timeout=None)` raises `ReportSlotTimeoutError` when it cannot get a slot in time. A sync `POST /batches` waits at most `SYNC_BATCH_SLOT_TIMEOUT_SECONDS`, then answers 429 `BATCH_EVALUATION_RATE_LIMITED` ("Batch evaluation workers are currently busy. Please retry or submit with sync=false.", `Retry-After: 5`) with no row written. Queued submissions are unaffected.
- **T014** "Evaluate in the background" (`sync=false`) is checked by default in `BatchAnomalyPanel`.
- **T015/T016** the four Feature 002 hardening items (`file_validator.py`, `statistical_engine.py`):
  1. a benign XLSX formula whose cached result is an empty string (Excel writes `t="str"` with `<v></v>`) is a missing value, so the column stays NUMERIC. The audited sheet's XML part is streamed once with `iterparse`, only when such a cell is met; 50k rows: 0.5 s of a 4.2 s audit;
  2. `voucher`, `check`, `seq`, `line` are identifier tokens; with >= 90% unique positive values, a column whose sorted unique steps equal the modal step >= 95% of the time is not Benford-eligible (steps binned within 1e-9 of the largest value);
  3. `REGISTER(`, `IMAGE(` and `_xlfn.IMAGE(` are dangerous; a command word (`cmd`, `powershell`, `pwsh`, `msexe`, `sh`, `bash`) counts only right after the formula prefix or before `|` / `!`, outside double-quoted literals;
  4. `MAX_PHYSICAL_ROWS_STANDARD` 250,000 / `MAX_PHYSICAL_ROWS_DEMO` 62,500 (`file_validator.physical_row_cap`): `_collect` counts every row read, blank CSV lines and openpyxl's gap/styled rows included ("Spreadsheet exceeds the maximum allowed physical row limit of 250,000 rows for standard accounts."); the job ends FAILED.
- **T017** `test_real_create_task_request_protobuf_for_audit_and_batch` (behind `importorskip`) builds real `tasks_v2.CreateTaskRequest` messages from the dispatcher's dicts. `google.cloud.tasks_v2` now imports on this host, so it runs locally too.
- **T018** `tests/unit/test_migration_safety.py`: every migration after `0004_tx_batch_evaluations` is rendered offline one revision at a time and fails on `DROP TABLE`, `DROP COLUMN`, `RENAME COLUMN`, `ALTER ... RENAME TO`, `ALTER COLUMN ... TYPE`, or `SET NOT NULL` on a column the migration gives no default, unless the file holds `# migration-safety: allow-contract`. Proved on snippets, on the real 0003→0004 upgrade/downgrade, and end to end with a synthetic `0005` beside copies of the real migrations.
- **T019** `tests/contract/test_operational_hardening_openapi.py` (byte identity, whole-API parity, live sweep and signed-export conformance); the 004 and 003 modules now treat the export as superseded by Feature 005 (see §2).
- Gates (T020): 2,443 backend tests pass against Compose Postgres (1 POSIX-only skip, about 78 s); ruff / format (103 files) / mypy (97 files) clean; 363 vitest tests (18 files), eslint and tsc clean. Every Red commit failed on the expected assertions. Mutation checks: maintenance service 12/12, slot timeout 5/5, hardening 14/15 (the survivor is equivalent), protobuf test 3/3.
- Rollout (2026-12-07):
  - Before the push, the branch was merged with `main` (PR #4) in a scratch worktree: 1,705 unit tests passed; ruff / format / mypy clean.
  - Cloud Scheduler job `quantis-maintenance-sweep` (`us-central1`, `0 * * * *`, POST `<api>/api/v1/internal/maintenance/sweep`, OIDC as `quantis-api-runner@quantis-cloud-jvf.iam.gserviceaccount.com` with the API URL as audience, `--attempt-deadline=60s`), created by the user. A manual run at 18:14 UTC answered 200 in both the Scheduler and the Cloud Run logs, so the OIDC check passed. The response counts are not logged; the first scheduled run was not checked.
  - Signed export against real GCS: the API returned the JSON body and the signed URL downloaded the workbook (user's check). Edge on production (`playwright-core`, `channel: "msedge"`): "Evaluate in the background" checked by default; "Download Highlighted Excel (.xlsx)" made one `fetch` to `/export` and one `document` navigation to `storage.googleapis.com`, and saved `FY2026_Travel_Expense_Reimbursements_audit_report.xlsx` (`PK` signature); no alert, no console error, no horizontal scroll at 390px.
  - A forced executive report on the travel sample took 19 s with `model_name: gemini-4-hydrogen`.
  - Not done: a live batch evaluation.

**Post-004 maintenance (branch `feat/vertex-gemini-4-hydrogen`, from `main` at `5bdb8ee`; merged as PR #3 `d1622b1`, then PR #4 `709a381`; no task in `tasks.md`).** Before it, `main` gained the ledger design system (`2ff3bbc`, `99f260e`: `FRONTEND_DESIGN.md`, self-hosted Source Serif 4 / Sans 3 / Code Pro, `components/ui/*`, a 280px master-detail workspace), bilingual READMEs (`117f8e0`) and the Apache 2.0 licence (`5bdb8ee`). Both workflows run on GitHub; CI and CD of `5bdb8ee` passed.
- **Production cutover done (2026-12-07).** CD deployed `d1622b1` (2026-12-06) and `709a381` (2026-12-07, 14:56 UTC). `quantis-api`'s environment (checked 2026-12-07) has no `VERTEX_MODEL_NAME` and no `VERTEX_TIMEOUT_SECONDS`, so it runs the code defaults: `gemini-4-hydrogen` at `GCP_LOCATION=global`, 35 s timeout, 8,192 output tokens (`VERTEX_AI_ENABLED=true`).
  - First live report (Q3 sample, 14:35 UTC) fell back: `LLM prose contains unverified quantitative figure: '74'`. The prompt states `[formula payload withheld: 74 characters]` (the 73-character `=HYPERLINK(...)` plus the neutralizing `'`), and the model quoted it. Fixed by PR #4 (`e44cab4` Red, `ea878d2` Green): both guards now allow the stated withheld length; another length is still refused. Gates: 2221 backend tests (1 POSIX-only skip), ruff / format (95) / mypy (89) clean; CI and CD passed on GitHub.
  - After the deploy, the regenerated Q3 report was credited "Narrative written by gemini-4-hydrogen" (14:57 UTC).
  - `DATABASE_URL` on `quantis-api` reads the secret `quantis-migration-database-url`, the Neon direct (non-pooler) host that `cd.yml` requires for migrations, so the runtime also connects directly, not through the pooler. Works at `max-instances=2`; noted for `agy`, not changed.
- **Ruling 3 smoke test** (`c2af064`, 2026-11-16): 3/3 batches passed with `gemini-3.5-flash` at `global` on `quantis-cloud-jvf`. Ruling 3 named `gemini-2.5-flash` in `us-central1`. The same commit dropped `maxItems` from the findings array of the response schema and told the model to quote only numbers it was shown, with no test (CI failed on mypy; fixed in `c5941b2`).
- **Gemini 4 Hydrogen, first attempt** (smoke test, `global`, 15 s timeout, 2026-12-06): the 5-candidate sample took 14.77 s (504 `DEADLINE_EXCEEDED`), then 13.75 s (`STOP`; 2,239 prompt, 949 output and 287 thinking tokens; guard read 27 figures, refused 0). The 2-candidate sample got 504 on all 3 attempts and fell back after 41.5 s. The 15-candidate batch got 429 `RESOURCE_EXHAUSTED` 3 times (shared capacity after five calls). This misses NFR-002 (< 10 s p95). `thinking_level=LOW` and `global` were accepted (no 400).
- **Gemini 4 Hydrogen, Ruling 3 passed** (reported by the user, `global`, `quantis-cloud-jvf`, 30 s timeout, 2026-12-06): 3/3 batches on the first attempt (9.46 s, 17.91 s, 25.43 s), 0 figures refused by the guard, 3,593 of 4,096 output tokens on the 15-candidate batch. Google retires Gemini 3.6/3.7 Flash on 2027-01-28 and recommends `gemini-4-hydrogen`. `agy` set the new defaults in `6e9b09b` (specs and `GEMINI.md`): timeout 35 s, `max_output_tokens` 8,192; NFR-002 / SC-001 are now < 30 s p95 and SC-004 is bounded per attempt.
- Branch commits:
  - `bcefe53`, `ce7ad27`: `VERTEX_MODEL_NAME` default `gemini-3.5-flash` (was `gemini-2.5-flash`), `GCP_LOCATION` default `global` (was `us-central1`; Hydrogen is not offered there). `_thinking_config`: models named `gemini-4*` get `ThinkingConfig(thinking_level=LOW)`, because Gemini 4 answers `thinking_budget` and `MINIMAL` with a 400 and thinks at HIGH by default. Flash models keep `thinking_budget=0`, others `None`. Moving to Hydrogen is a one-variable change. The smoke-test harness reads its default model and location from `Settings` and gained `--model`.
  - `4e96a6b`: `cd.yml` starts on `workflow_run` (CI `completed` on `main`). The job runs only if that CI run succeeded on a `push`, or on a manual dispatch from `main`. `DEPLOY_SHA` (`workflow_run.head_sha || github.sha`) is checked out, tags both images and names the candidate, because a `workflow_run`'s own SHA is `main`'s latest commit. **Takes effect only once `cd.yml` is on `main`**; never run on GitHub yet.
  - `fcb6684`: tests for `c2af064` (the SDK-converted schema has no `maxItems` on the findings array, each enrichment keeps its flag bound, a reply over 1,000 findings is still refused, the task text keeps the instruction). Mutation-checked (3 of 3).
  - `47474d4`: every action at its first Node 24 major (checkout v5, setup-node v5, setup-uv v7, gitleaks-action v3, auth v3, setup-gcloud v3); `test_every_action_runs_on_node_24` makes a new action declare its first Node 24 major.
  - `f1a71ab`: `frontend/public/favicon.svg` (an ink "Q" over the carried total's double rule on ledger paper; tokens only) + `tests/favicon.test.ts`.
  - Hydrogen defaults (after `6e9b09b`): `VERTEX_MODEL_NAME` `gemini-4-hydrogen`, `VERTEX_TIMEOUT_SECONDS` 35.0 (`Settings`, `.env.example`, `test_config.py`); `MAX_OUTPUT_TOKENS` 8192 in both advisors; the "not retried: same prompt, temperature 0" comments now say that Gemini 4 fixes temperature at 1.0 and the reconciliation and numeral guard are the guarantee; frontend `model_name` doc comments. The smoke-test harness's check is `latency_under_limit` (was `latency_under_15s`); after `agy`'s review nit it compares each attempt with the run's own `settings.VERTEX_TIMEOUT_SECONDS` (the default, or a `VERTEX_TIMEOUT_SECONDS` environment variable), and the module constant `LATENCY_LIMIT_SECONDS` is gone. `tests/unit/test_vertex_smoke_test.py` loads the script from its file, runs dry runs (a stepping clock makes every attempt take 2 s: limits 1 / 2 / 3 s give False / False / True) and pins the `resolve_model` / `resolve_location` precedence (those pass on the old code too).
  - Follow-up (user's decisions): `EVALUATION_TIMEOUT_MS` (`batchApi.ts`) and `EXECUTIVE_REPORT_TIMEOUT_MS` (`auditApi.ts`) 120 s → 150 s (upload and export stay 120 s), tests in `batchApi.test.ts` / `auditApi.test.ts`; both READMEs name `gemini-4-hydrogen` and say determinism comes from the Python reconciliation and the numeral guard, not from temperature.
- Gates (after the Hydrogen defaults): the full backend suite passes against Compose Postgres (2,210 tests, 1 POSIX-only skip, about 76 s; unit + contract + integration); ruff / format (95 files) / mypy (89 files) clean; `vertex_smoke_test.py --dry-run` passes 3/3 (exit 0); 352 vitest tests (18 files), eslint and tsc clean. Red was 9 failures, each on the expected assertion. `actionlint` was not run.


**Feature 004 (`specs/004-automated-cloud-delivery-anomaly-detection/`, branch `feature/004-ci-cd-cloud-deployment-vertex-ai`): Phases 1–2 (T001–T008, `000d638`..`4a16626`), Phase 3 / US1 (T009–T013, `b7ea27f`..`a0b8684`, approved by `agy` on 2026-11-12), Phase 4 / US2 (T014–T017, `0626906`..`001b6e9`), Phase 5 / US3 (T018–T026, `08d00d6`..`e4c9cbb`, including `13c13c9` and `9e84052`), Post-Phase 5 Hardening (`T026a`–`T026c`, `345c004`, `d7a8a86`, `dc2964b`, `9cc1b07`, `a2b36b5`), and Phase 6 / Polish (`T027`–`T030`, `defc44b`) are implemented and APPROVED by `agy` on 2026-11-14 (0 blockers, 33 / 33 tasks complete & signed off). The work was merged to `main` and deployed; Ruling 3's smoke test ran on 2026-11-16 (see the post-004 block above).**

Feature 004 Pre-Smoke-Test Guard Refinement (T026c, agy's Ruling 1a):
- **Red** (`9cc1b07`, 32 failures) and **Green** (`a2b36b5`) in section (6) of `tests/unit/test_batch_anomaly_service.py` and in `services/batch_anomaly_service.py`:
  1. `reconcile_batch_synthesis` also checks each model flag a finding keeps: `finding.audit_flags[len(candidate.audit_flags):]`, as returned (neutralized, cut to 120 characters). A flag past the ten-flag bound, on an unflagged row or in a row's later enrichment is not returned and not checked. The flags of an enrichment are checked even when its explanation is too short to be used.
  2. `batch_ground_truth_figures(transactions, baseline, reconciled=None)` no longer holds the reconciled batch score or the enriched confidences. `reconciled` is read for the counts only (item 4).
  3. Row numbers and amounts come from `baseline.anomalies` only. `_AmountStatistics` has `minimum` and `maximum`, and `figures()` returns them. `batch_identifier_figures(batch_name, anomalies)` now takes the candidates: tokens of the non-formula batch name and of each candidate's `_IDENTIFIER_FIELDS` that are not in its `formula_fields`.
  4. Counts are taken over `reconciled.anomalies` when given, else `baseline.anomalies`: by severity, by primary `anomaly_category`, and by every matched rule (`categories`), each with its share of the findings and of the transactions.
  5. New figures: the anomaly rate and its clean complement; each candidate's share of the volume and of the exposure (when positive) and its multiple of the median (when positive); `RISK_TIER_FLOORS` (20 / 50 / 75) in `RULE_FIGURES` (22 constants now).
- Gates: 256 tests in the unit module; 2196 backend tests pass (1 POSIX-only skip) in about 73 s; ruff, format (93 files) and mypy (88 files) are clean. 33 mutations of the change, all caught. Frontend sources are unchanged, so its gates were not re-run.
- No reviewer subagent looked at T026c. The builder's notes for `agy` are in §8.
- **Ruling 3 smoke test harness.** The harness is `backend/scripts/vertex_smoke_test.py` (not in the Docker image, which copies only `app/` and `alembic/`; covered by `ruff check .` but not by the `mypy app tests` gate). It drives the service's own `evaluate_batch` path for both sample batches and a synthetic batch of 60 payments with exactly 15 candidates, and records each attempt's latency, `finish_reason` and token usage, the evaluation mode, the fallback reason and every figure the guard refuses.
  - Run from `backend/`: `..\.venv\Scripts\python.exe scripts\vertex_smoke_test.py --project-id <id> [--location <loc>] [--out results.json]`. The project is `--project-id`, else `GCP_PROJECT_ID`, else the ADC project; the location is `--location`, else `VERTEX_AI_LOCATION`, else `GCP_LOCATION`, else the `Settings` default (`global`); the model is `--model`, else `VERTEX_MODEL_NAME`, else the `Settings` default. It needs `$env:PYTHONPATH="."` (without it: `No module named 'app'`, also before the branch).
  - It resolves and refreshes Application Default Credentials (`google.auth.default()`) before any batch runs. Exit status: 0 when every check passed, 1 when a check failed, 2 when the project or the credentials are missing.
  - `--dry-run` (a canned reply instead of Vertex AI, no credentials) passes: 3 batches, all checks true.

Feature 004 Post-Phase 5 Hardening (T026a–T026b, the batch prose numeral guard, FR-010):
- **T026a** (`345c004`, Red: 108 failures) section (6) of `tests/unit/test_batch_anomaly_service.py`.
- **T026b** (`d7a8a86`) in `services/batch_anomaly_service.py`:
  - `reconcile_batch_synthesis(synthesis, baseline, *, model_name, batch_name, transactions)`: the two new keyword arguments are required, because the ruled allow-list needs every submitted row. `evaluate_batch` is its only caller.
  - `batch_ground_truth_figures(transactions, baseline, reconciled=None) -> list[float]` is Ruling 1's allow-list, unsigned and unrounded:
    - totals, `candidates_shown` and the baseline score;
    - severity and primary-category counts over `baseline.anomalies`, with their shares of the findings and of the transactions, and the exposure's share of the volume;
    - the statistics of the absolute amounts (`_amount_statistics`, shared with `_outlier_hits`);
    - `RULE_FIGURES` (the 19 ruled constants, derived from the rule constants);
    - every row number and `abs(amount)`;
    - each candidate's confidence (also ×100) and the numerals of its deterministic explanation and flags;
    - with `reconciled`, the reconciled score and the enriched confidences.
  - `batch_identifier_figures(batch_name, transactions)`: whole `_SOURCE_NUMERAL_PATTERN` tokens of the batch name (after `removeprefix("'")`) and of every transaction's id, counterparty and timestamp. Formula text gives none.
  - `_validate_batch_prose_numerals(texts, *, allowed, exempt)` reads the model's raw `summary_narrative` and the explanation of each enrichment that is used (a row's first enrichment, on a flagged row, at least 10 characters once trimmed). An unverified figure raises `AdvisorUnavailableError("LLM batch prose contains unverified quantitative figure: '<literal>'")`.
  - The fallback warning now ends with the reason, so a refused figure can be told from an outage in the logs.
  - `SPLITTING_BAND_PER_MILLE = (850, 999)` is the one source of the splitting band (`_splitting_band`, and the 85 / 99.9 in `RULE_FIGURES`).
- The ruling writes `_is_audit_figure(figure, exact_figures, rounded_figures)`; the real helper takes `(figure, allowed)` and is called that way.
- **Review** (reviewer subagent, `345c004..d7a8a86`): nothing critical, no implementation bug, no behaviour change from the refactor (3,000 random batches compared with the previous module). Important 1 (two test gaps) and minors 3, 4 and 5 are fixed in `dc2964b`. Its findings about the ruling itself are in §8.

Hardening gates (T026a–T026b): 225 tests in the unit module; 52 mutations of the guard, all caught. T026c changed items of the list above: see the T026c block.

Feature 004 Phase 6 (T027–T030, verification only; no source change was needed):
- **T027**: the four contract modules pass (271 tests). The 004 copy is byte-identical to the canonical spec. An independent script (every `$ref` inlined, prose dropped, `const` read as a one-value `enum`) compared the generated document with `specs/openapi.yaml`: 18 operations on each side, 0 structural differences, and `ErrorCode` the only generated-only schema. The 001 / 002 / 003 copies hold 6 / 10 / 13 operations, each identical to the canonical operation apart from the error-code enum, which is an ordered subset (9 / 13 / 15 of 17 codes).
- **T028**: `ruff check`, `ruff format --check` (93 files) and `mypy app tests` (88 files) are clean.
- **T029**: eslint and tsc are clean; 238 vitest tests pass (15 files). Frontend sources are unchanged since Phase 5.
- **T030**:
  - `pytest --cov=app --cov-report=term-missing`: 2165 tests pass (1 POSIX-only skip) in about 105 s; 95% coverage overall, 93% for `batch_anomaly_service.py`. One earlier full run hit the known `*.XLSX.tmp` flake in `test_audit_endpoints.py` (see "Flaky test" below); the module passed when re-run.
  - Loopback: tests, the CI service container and `.env.example` connect to `127.0.0.1`; the quickstart and the OpenAPI `servers` say `http://localhost:8000`. The only `localhost` in code is the browser side, as in feature 003 Phase 6: the frontend's default `API_BASE_URL` and the default `CORS_ORIGINS`.
  - Quickstart Scenarios 1–3 against live uvicorn + Postgres with `VERTEX_AI_ENABLED=false` (run again after the review fix): 31 of 31 checks passed.
    - Health took 6 ms; the documented sync batch 32 ms (201, ELEVATED 54.74, 6 transactions, volume 171805.0, TXN-005 `AMOUNT_OUTLIER` HIGH and TXN-006 `DUPLICATE_TRANSACTION` HIGH, `DETERMINISTIC_FALLBACK`); the queued one was acknowledged in 23 ms and completed with the same result.
    - A standard user got 404 with the documented body for a demo user's batch and for a sample, and an empty list.
    - The worker route answered 401 `AUTH_TOKEN_INVALID` with no token, a forged token and a Quantis access token.
    - The 11th submission got 429 with `Retry-After`.
  - Scenario 1, step 2 (workflow contents) is covered by `tests/unit/test_cicd_workflows.py`.
- Not done in Phase 6: a browser pass (no UI change since Phase 5's 9 of 9), any run on GitHub, and any live Vertex AI call (so the guard has never seen real model output; Ruling 3's smoke test is still owed before `VERTEX_AI_ENABLED=true`).

Feature 004 Phase 5 added:
- **T018** (`08d00d6`) contract tests for the three batch operations, the seven feature 004 schemas and whole-API parity with the canonical spec (`test_batch_anomaly_openapi.py`).
- **T019** (`e9054c7`) `tests/unit/test_batch_anomaly_service.py` (DB-free, fake Vertex client). **T020** (`53fb92e`) `tests/integration/test_batch_endpoints.py`. Both were Red on import.
- **T021** (`86f7512`) `enforce_batch_evaluation_rate_limit` (route dependency, before auth and body validation, so every attempt counts) and `app.state.batch_evaluation_rate_limiter`.
- **T022** (`d664a39`) `services/batch_anomaly_service.py` replaces the T017 placeholder:
  - **Stage A** `detect_anomalies` / `build_deterministic_assessment`: at most one `CandidateAnomaly` per transaction, under its gravest rule (severity, then confidence, then category order); the other matched rules stay in `categories` and the flags.
    - `AMOUNT_OUTLIER` on absolute amounts, upper tail only (review fix): Modified Z > 3.5 (MAD > 0), else Z > 3.0 (population sigma > 0), or above Tukey's upper fence (n >= 4, IQR > 0). HIGH 0.85 beyond twice the cut-off, else MEDIUM 0.75; fence only: LOW 0.6.
    - `DUPLICATE_TRANSACTION` HIGH 0.95 on later repeats of `(counterparty.lower(), round(abs(amount), 2), date)`; the date is the written ISO date, else the first ten characters.
    - `ROUND_NUMBER_SPIKE` MEDIUM 0.7; `THRESHOLD_SPLITTING` HIGH 0.78 (band `[0.85·L, 0.999·L]`, same counterparty, within 24 h inclusive, ISO timestamps only).
    - `SUSPICIOUS_DESCRIPTION_OR_INJECTION` on description and counterparty: formula triggers (`file_validator.is_formula_injection`) CRITICAL 0.95; the six phrases (whole words, `-`/`_`/spaces equivalent, per field) MEDIUM 0.7.
    - transaction_id, counterparty and timestamp are neutralized and cut to 128/255/64; the batch name to 255.
    - Score: 0 without findings, else `min(100, Σw + 25·exposure/volume)` (w = 25/15/8/3), tiers 20/50/75.
  - **Stage B** `VertexAIBatchAdvisor` (feature 003's client factory, `_is_transient`, backoff and `_thinking_config`; `VERTEX_MAX_RETRIES` attempts) with `BATCH_ANOMALY_SYSTEM_PROMPT` verbatim from plan.md and `LLMBatchEvaluationSynthesis` / `LLMTransactionEnrichment` (finite scores; 1–10 flags; explanation 10–1500). `build_batch_prompt` sends the 15 gravest candidates (review fix, was 25) and the batch figures as JSON. It never sends descriptions or categories, and withholds formula text (`[formula payload withheld: N characters]`).
  - **Stage C** `reconcile_batch_synthesis`: findings, totals and exposure from Stage A. The model may raise a severity and pick another rule the transaction matched; its flags are added after the deterministic ones (max 10, 120 characters each). Its text is neutralized. Its batch score is clamped and floored at the deterministic score (review fix). `evaluate_batch` never asks the model about a clean batch (so it is `DETERMINISTIC_FALLBACK`), and any failure returns the deterministic assessment.
  - **Samples** `Q4_2026_Wire_Disbursements_Batch` (60 wires, CRITICAL 92.55: formula, override wording, a split pair, an outlier) and `FY2026_Corporate_Card_Settlements` (40 settlements, MODERATE 25.02: a duplicate, a round-number spike), from fixed seeds; UUIDv5 ids under `urn:quantis-cloud:demo-sample-batches`; `ensure_demo_sample_batches` inserts ON CONFLICT DO NOTHING on demo reads.
  - `create_batch_evaluation`: sync commits first (releasing the connection), then evaluates in `report_worker_slot()` + `to_thread`. Queued: the payload `{batch_id}.batch.json` is written before the QUEUED row. Also `fail_undispatched_batch`, `list_batch_evaluations_for_user` and `get_batch_evaluation_for_user` (`selectinload`, 404 "Transaction batch evaluation not found.").
  - `process_batch_evaluation` mirrors the audit worker: slot, then a conditional QUEUED→RUNNING claim; FAILED with a user-safe message for a missing or unreadable payload, an unexpected error or a cancellation; the payload is deleted in `finally`.
  - `conftest.db_session` also binds `batch_anomaly_service.get_sessionmaker` to the test connection.
- **T023** (`e0ebc04`) `endpoints/batches.py`: 201 (sync) or 202 (queued, dispatched through `deps.get_batch_task_dispatcher`; a dispatch failure answers 202 with the batch FAILED and its payload removed), list and get. Router mounted after audits.
- **T024** (`7321667`) `services/batchApi.ts` (`createTransactionBatch` with a 120 s timeout, `listTransactionBatches`, `getTransactionBatch`) + `tests/batchApi.test.ts`.
- **T026** (`30d4e4c`) `tests/WorkspaceBatchAnomalyFlow.test.tsx` + `tests/batchFixtures.ts` (Red first). `WorkspaceAuditFlow` answers `GET /batches` by default, and `AuthFlow.authCalls` ignores batch calls.
- **T025** (`26d1a40`, example fix `13c13c9`) `components/BatchAnomalyPanel.tsx`, mounted below the audit workspace in `WorkspacePage`:
  - the form: name, currency, JSON transactions, "Load the example batch", "Evaluate in the background", with client-side JSON checks;
  - the batch list (newest first; samples badged);
  - the selected batch: the risk score on a ruled 0–100 scale banded by tier (`role="meter"`), volume, exposure (double rule), the narrative, an attribution badge ("Assessed by the Quantis rules engine…" / "AI-enriched by <model>"), and each flagged transaction with severity, category, amount, a confidence meter, audit flags and the explanation;
  - queued batches are polled every 1.5 s, at most 120 times.
- **Review** (reviewer subagent, `08d00d6..13c13c9`): no critical issues. Important 1–3 and minors 5, 7 and 9 are fixed in `9e84052`. Important 4 and the remaining minors are in §8.

Feature 004 Phase 5 gates: 2062 backend tests pass (1 POSIX-only skip); ruff, format and mypy are clean (88 files). 238 frontend tests pass; eslint and tsc are clean. The new unit and panel tests were mutation-checked (15 mutations, all caught after two tests were added).
- Quickstart Scenarios 1–3, run against live uvicorn + Postgres before the review fixes: 15 of 15 checks passed.
  - Health took 3 ms, a sync batch 46 ms, a queued acknowledgement 44 ms, and the queued batch completed.
  - Cross-tenant reads got 404 with the documented body.
  - The worker route answered 401 with no token and with a Quantis token.
  - The 11th submission from one IP got 429 with `Retry-After`.
- Edge browser pass (the MCP's `playwright-core`, `channel: "msedge"`): 9 of 9 checks passed. Open the app at `http://localhost:5173`, because `CORS_ORIGINS` allows only that origin, not `127.0.0.1`.
- No live Vertex AI call has been made.

Feature 004 Phase 4 added:
- **Phase 3 warning** (`93d8cff`): `ci.yml` grants `pull-requests: read` beside `contents: read`, because `gitleaks-action@v2` lists a pull request's commits. Unverified until a run on GitHub.
- **T014** `tests/contract/test_batch_anomaly_openapi.py` (+11): `executeBatchEvaluationTask` live, with Google's ID token check monkeypatched: 200 `MessageResponse`; 401 for no token, a forged token, `Basic`, a Quantis access token and a blank OIDC configuration; 422. The route must call the worker with `raise_on_claim_error=True`, and a worker error must leave the route (review fix). The generated operation matches the spec (parameters, response codes and schemas; not prose).
- **T015** `tests/unit/test_cloud_tasks_and_gcs.py` (+20, DB-free): the batch key, the key pattern, the JSON media type, the local and fake-GCS round trips, and both dispatchers' `dispatch_batch_evaluation`.
- **T016** `storage_service`: `batch_key(batch_id)` is `{batch_id}.batch.json`; `_KEY_PATTERN` admits it; `_media_type` returns `application/json` for `.json` keys.
- **T017**:
  - `task_dispatcher`: `BATCH_TASK_PATH_TEMPLATE` and `dispatch_batch_evaluation` on the protocol and both dispatchers. `CloudTasksDispatcher._create_task` and `_create_batch_task` share `_enqueue(path)`, which keeps the plain-dict request and the lazy `tasks_v2` import.
  - `endpoints/tasks.py`: `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` (`executeBatchEvaluationTask`), guarded by `verify_cloud_tasks_oidc_token`.
  - `services/batch_anomaly_service.py` is new and holds only a **placeholder** `process_batch_evaluation` (see §8). T022 replaces its body.

Phase 4 was reviewed by a reviewer subagent (`b9c36ca..32e739a`): nothing critical or important. Two test fixes followed (a worker-error test; a fixture that no longer calls `monkeypatch.undo()`); the remaining minors are in §8.

Feature 004 Phase 4 gates: 1858 backend tests pass (1 POSIX-only skip), ruff/format (89 files) and mypy (84 files) clean. The Red commits `0626906` and `e9a8f5f` fail on their own by design. Frontend sources are unchanged, so its gates were not re-run. The new tests were mutation-checked (7 mutations, all caught). The route was exercised through the ASGI test client only, not against live uvicorn.

Feature 004 Phase 3 added:
- **T009** `tests/contract/test_batch_anomaly_openapi.py` (7): the live 200 against the canonical spec, with and without a bad token, in `local`/`staging`/`production`, in an app where any database access fails the test; the generated operation and `HealthResponse` schema match the spec. Whole-API parity is still T018.
- **T010** `tests/unit/test_cicd_workflows.py` (26, DB-free): parses both workflows with pyyaml. `workflow()` renames the YAML 1.1 `True` key back to `on`.
- **T011** `endpoints/health.py`: `GET /api/v1/health` (`getServiceHealth`, tag `system`), mounted first in the router. It reads `get_settings().ENV` and never touches the database.
- **T012** `.github/workflows/ci.yml`: jobs `secret-scan` (gitleaks, full history), `backend-ci` (`uv sync --frozen --extra dev`, then `uv run --no-sync` for ruff, format, mypy, alembic and `pytest --cov=app`; `postgres:16-alpine` on `127.0.0.1:5432:5432`; a per-run `JWT_SECRET_KEY`) and `frontend-ci` (Node 22).
- **T013** `.github/workflows/cd.yml`: one job, `deploy`, whose steps run in this order:
  1. WIF auth (`vars.GCP_PROJECT_NUMBER`, `vars.GCP_PROJECT_ID`), `setup-gcloud`, Docker auth.
  2. Build and push `quantis-api` and `quantis-web`, tagged with the commit SHA. The web build needs `vars.API_BASE_URL` and fails without it.
  3. **Migrations**: `alembic upgrade head` runs inside the image just built. Its URL is read from the Secret Manager secret `quantis-migration-database-url`, masked, and refused when the host contains `-pooler`.
  4. Deploy both services with `--no-traffic --tag=candidate-<sha7>`. The API also gets its runtime service account, 1 GiB, 1 CPU and `ENV=production`.
  5. Smoke checks on the tagged URLs: `curl --fail --silent --show-error --retry 3 --retry-delay 5 --retry-all-errors --max-time 30`. The API body must say `status "ok"`, `service "quantis-api"`, `environment "production"`.
  6. `update-traffic --to-latest` for the API, then the web; then the candidate tags are removed.
  - Workflow-level `concurrency: {group: cd-production, cancel-in-progress: false}`. No GitHub secret is read.
- `frontend/Dockerfile` takes the build argument `VITE_API_BASE_URL`. Without it the bundle keeps its `http://localhost:8000` default (checked by building the image both ways).

Feature 004 Phase 3 gates: 1827 backend tests pass (1 POSIX-only skip), ruff/format/mypy clean (83 files). Frontend sources are unchanged, so its gates were not re-run. Quickstart Scenario 1, step 1, against live uvicorn: 200 in 3 ms with the documented body.

Feature 004 Phases 1–2 added:
- **T001**: `google-cloud-aiplatform` (1.165.1) and `pytest-cov` (6.3.0), with a mypy override for `google.cloud.aiplatform` / `vertexai`. The lock moved `protobuf` 7.36.2 → 6.33.6 and `python-dateutil` 4.0.0 → 2.9.0.post0 (capped by the new SDK), and added `google-cloud-bigquery`, `google-cloud-resource-manager`, `docstring-parser`, `six` and `coverage`. Nothing imports the SDK yet. `pytest --cov=app` works on this host.
- **T002/T003**: `BATCH_EVALUATION_RATE_LIMIT_PER_HOUR` (default 10, `gt=0`) in `Settings` and `.env.example`.
- **T004**:
  - `ErrorCode` gained `BATCH_EVALUATION_NOT_FOUND` and `BATCH_EVALUATION_RATE_LIMITED` before `VALIDATION_ERROR`.
  - `test_executive_reporting_openapi.py` no longer expects the 003 copy to be byte-identical to the canonical spec. It checks that the copy is the exact 001 + 002 + 003 subset (operations, paths, schemas, ordered error codes), and compares the generated `/openapi.json` with that slice using subset checks. It also pins `ErrorCode` to the canonical enum, in order.
  - Whole-API parity with the canonical spec is not checked by any module until `test_batch_anomaly_openapi.py` exists (T018).
- **T005** `models/transaction_batch.py`:
  - `TransactionBatchEvaluation` and `FlaggedTransactionAnomaly`, with the `Literal` aliases `BatchEvaluationStatus`, `BatchEvaluationMode`, `BatchRiskTier` and `TransactionAnomalyCategory` (severity reuses `AnomalySeverity`).
  - Every defaulted column has both a Python default and a server default.
  - `TransactionBatchEvaluation.anomalies` is a one-to-many relationship (`cascade="all, delete-orphan"`, `passive_deletes=True`). T022 must load it with `selectinload`.
  - Tests: `tests/unit/test_audit_models.py` (DB-free) and `tests/integration/test_transaction_batch_models.py`.
- **T006**: migration `0004_tx_batch_evaluations` (revises `0003_exec_report_export`). `test_migrations.py` also compares the batch tables' server defaults between a migrated database and a `create_all` one. The dev DB is at `0004_tx_batch_evaluations`.
- **T007** `schemas/batch.py`: the seven feature 004 components, `clamp_batch_risk_score` and `clamp_confidence_score`. `tests/unit/test_batch_schemas.py` compares requests in validation mode and responses in serialization mode with `specs/openapi.yaml`.
  - `transaction_id`, `timestamp`, `counterparty` and `batch_name` are trimmed before their length limits apply. `category` and `description` are not trimmed.
  - `amount` uses `allow_inf_nan=False`.
- **T008**: `frontend/src/types/batch.ts`; both codes in the frontend `ErrorCode` and `KNOWN_ERROR_CODES`; `describeError` wording for both. Type tests are in `tests/batchTypes.test.ts` (they fail in `tsc`, not in vitest).

Feature 004 Phase 1–2 gates: 1791 backend tests pass (1 POSIX-only skip), ruff/format/mypy clean (80 files); 219 frontend tests, eslint/tsc clean. The schema, model and type tests were mutation-checked.

**Feature 003 (`specs/003-executive-reporting-engine/`, branch `feat/003-executive-reporting-export`): Phases 1–5 implemented. Phases 1–3 were approved by `agy` (2026-11-06). Phase 4 (T018–T025) was approved by `agy` on 2026-11-09 (APPROVED, 0 blockers). That verdict ratified every Phase 4 commit and spec-silent choice. It also moved Cloud Run to 1 GiB, SC-003 to < 30 s, and added T031a/T031b (spec commit `3e63e38`). Phase 5 / US3 (T026–T031 + T031a/T031b) is implemented (`02a6484`..`9a85709`). It was reviewed by a reviewer subagent: nothing critical; the fixes are in `33dad7c` and `ede5e1d`. `agy` approved Phase 5 on 2026-11-09 (APPROVED, 0 blockers; spec commit `a4ca08f`). Phase 6 / Polish (T032–T035) is done: feature 003 is fully implemented. Next: `agy`'s sign-off on Phase 6. No reviewer subagent looked at Phase 6 (its only code change is three placeholder URLs in unit tests).**

Phase 6 (T032–T035, verification only):
- **T032**: the three contract modules pass (195 tests). An independent script also inlined every `$ref` and compared the whole generated document with `specs/openapi.yaml`: 13 operations on each side and 0 structural differences. The 003 copy is byte-identical to the canonical spec. Still not compared, as since T040: prose, `servers`, the top-level `tags` list and `info.contact`.
- **T033**: `ruff check`, `ruff format --check` (80 files) and `mypy app tests` (76 files) are clean.
- **T034**: eslint and tsc are clean; 206 vitest tests pass (12 files).
- **T035**:
  - 1575 backend tests pass (1 POSIX-only skip), in about 60 s.
  - FR-008: the quickstart and the OpenAPI `servers` use `http://localhost:8000`; `conftest.py`, `test_migrations.py`, `.env.example` and Compose use `127.0.0.1`. Three DB-free unit tests (`test_database.py`, `test_security.py`, `test_storage_service.py`) still had a `localhost:5432` placeholder `DATABASE_URL` that is never connected to; they now use `127.0.0.1`. Left as they are, for `agy` (§8): the frontend's default `API_BASE_URL` and the default `CORS_ORIGINS`.
  - Quickstart Scenarios 1–3 were run with curl against live uvicorn + Postgres: 58 of 58 checks passed.
    - Scenario 1: the Q3 sample's report has 14 anomalies (1/6/1/6), 7 patterns, 6 actions and an exposure of 283,900.00 USD on `amount_usd`. Cached reads took at most 12 ms. `force=true` gave a newer `generated_at`. The 11th generation in the hour was 429 with `Retry-After`, and cached reads still answered 200.
    - Scenario 2: the export was 200 in 0.15 s (11 ms cached) with the documented filename; 363 rows; row 123's memo is `'`-prefixed text; 0 formula cells; a 14-row log with an A2 freeze and `A1:G15` filtered.
    - Scenario 3: a standard user gets 404 on `/executive-report` and `/export`, for a sample and for a demo user's upload. The worker endpoint answers 401 with no token, a forged token and a Quantis access token.
  - Browser pass (first one for the 003 UI): the Playwright MCP still needs Chrome, so a script used the MCP's own `playwright-core` from the npx cache with `channel: "msedge"`. 19 of 20 checks passed: the report panel, a keyboard "Regenerate report", the 429 alert with the old report kept, the export download with the documented filename, and no horizontal scroll at 390px. The one failure is the known favicon 404 (§8).
- Not verified in Phase 6: anything against real GCS, Cloud Tasks, OIDC or Vertex AI (same list as Phase 5).

Phase 5 added:
- **T026** (contract, `test_executive_reporting_openapi.py`):
  - `executeAuditJobTask` live: 200 `MessageResponse` (an unknown job is skipped idempotently), 401 ×4 (no token, forged, `Basic`, a Quantis access token), 422.
  - **Whole-API parity** (ahead of T032): the generated operations are exactly the canonical ones; every operation matches structurally; the component-schema set equals the spec's (plus `ErrorCode`); security schemes match.
- **T027** `tests/unit/test_cloud_tasks_and_gcs.py` (DB-free; fake GCS bucket and Cloud Tasks client; `google.oauth2.id_token.verify_oauth2_token` monkeypatched).
- **T028** (integration):
  - `SigningStorage` (local files that sign) gives a 307 with `Location`, `X-Export-Expires-At` (Z suffix) and an empty body.
  - A cached export is signed with zero reads and no rebuild; an evicted one is rebuilt before signing.
  - The lifetime comes from `GCS_SIGNED_URL_EXPIRE_SECONDS`; samples redirect too; BOLA still answers 404 with no `Location`.
  - `RecordingDispatcher`: an upload is dispatched and stays PENDING; a rejected upload is not dispatched.
  - The OIDC worker turns a PENDING job COMPLETED (63 rows, 12 findings), and a redelivery is idempotent. Bad tokens get 401 and leave the job PENDING; so does a blank `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL`.
- **T029** `storage_service`:
  - `StorageProvider.signed_download_url(key, *, download_filename, expires_seconds=900) -> (url, UTC expiry) | None`. `LocalStorageProvider` returns None, so the API streams the bytes.
  - `GCSStorageProvider(bucket, client=None, credentials=None)`:
    - every call runs in a worker thread, including the lazy ADC client creation;
    - `save` stores the object with its media type;
    - `read` turns NotFound into `FileNotFoundError`; `delete` of a missing object is a no-op;
    - signing checks `blob.exists()` first and never downloads the object; the V4 GET URL carries `response_disposition='attachment; filename="..."'`.
  - Credentials that cannot sign locally (Cloud Run metadata server) are refreshed, then sign through IAM signBlob (`service_account_email` + `access_token`).
  - `get_storage_provider` caches one provider per `GCS_UPLOAD_BUCKET`; a blank bucket is a `ValueError` (per request, see §8).
- **T030** `services/task_dispatcher.py`:
  - `TaskDispatcher.dispatch_audit_job(job_id, background_tasks)`, with two implementations:
    - `LocalTaskDispatcher`: `BackgroundTasks.add_task(audit_service.process_audit_job, …)`.
    - `CloudTasksDispatcher`: `create_task` with an OIDC token, in a worker thread. The request is a plain dict and `google.cloud.tasks_v2` is imported lazily, because **Smart App Control blocks gRPC's `cygrpc` .pyd on this host**: `tasks_v2` cannot be imported locally at all.
  - `get_task_dispatcher(settings)`: `ENV=local`, or no `CLOUD_TASKS_QUEUE_PATH`, means background tasks. Otherwise it returns one cached Cloud Tasks dispatcher; missing settings are a `ValueError`.
  - `verify_cloud_tasks_oidc_token`:
    - runs `verify_oauth2_token` in a thread against `CLOUD_TASKS_OIDC_AUDIENCE`;
    - then requires `email == CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL` and `email_verified is True`;
    - a blank audience or email setting refuses every token;
    - any failure is 401 `AUTH_TOKEN_INVALID` with `WWW-Authenticate: Bearer`.
- **T031**:
  - `endpoints/tasks.py` serves `POST /api/v1/internal/tasks/audit-jobs/{job_id}` (`executeAuditJobTask`, tags `["tasks"]`), mounted in the router.
  - `deps.get_audit_task_dispatcher`; `POST /audits` dispatches through it.
  - `export_audit_workbook_for_user` returns `ExportedWorkbook | SignedWorkbookUrl`. The endpoint answers 307 with `Location` and `X-Export-Expires-At` (`astimezone(UTC).isoformat().replace("+00:00", "Z")`) and an empty body.
- **T031a/T031b** (numeral guard, `executive_report_service`):
  - Exempt: `BENFORD_EXPECTED_PCTS` and `EXEMPT_TIMEFRAME_FIGURES` (14/24/30/48/60/72/90), as exact values in `EXEMPT_PROSE_FIGURES`.
  - The allow-list adds each severity's and class's share of `total_detected_anomalies` (%).
  - Name exemptions are whole `_SOURCE_NUMERAL_PATTERN` tokens: `Q3_2026_…` exempts 3 and 2026, not 20, 26 or 202.
  - Precision (after the review): figures are checked at their written precision against the unrounded audit figures.
    - A whole number or one decimal must be within half a step, so it may round either way at the half.
    - Two or more decimals must be within one cent, so `1,234.60` is still rejected for 1,234.5678. The builder kept agy's earlier rule here, deviating from "1-decimal rounding for all literals"; see §8.
  - Magnitude suffixes `K/M/B/MM/mn/bn` are checked the same way after scaling; `$0M` is refused.
  - Hyphen compounds: both sides of ranges, and number-word compounds (`5,555-row`), are checked. Dates (three parts) are still skipped.
  - ISO codes glued to a figure (`USD777,000`) are split off first.
  - `ground_truth_figures` still returns the rounded set (2, 1 and 0 decimals).
- **Review fixes** (`33dad7c`):
  - If dispatch fails (Cloud Tasks refuses the task), the job is marked FAILED with `DISPATCH_FAILURE_MESSAGE` and its upload is deleted. The 202 reports the FAILED job; there is no bare 500 and no job stuck PENDING.
  - The worker endpoint calls `process_audit_job(job_id, raise_on_claim_error=True)`, so a failed claim (database down) is a 500 and Cloud Tasks retries.
  - GCS API and signBlob errors surface as `OSError`, and a fresh build whose URL cannot be signed is delivered as bytes.
  - User ADC credentials refuse to sign with a clear error; the download filename is checked before it is quoted.
  - One shared google-auth `Request` is used for refreshes and certificate fetches.

Phase 5 gates:
- Backend: 1575 tests pass (1 POSIX-only skip); ruff, format and mypy are clean.
- Frontend: unchanged; 206 tests pass, and eslint and tsc are clean.
- Live uvicorn (quickstart Scenario 3, step 2): the worker endpoint answers 401 `AUTH_TOKEN_INVALID` both with no token and with a forged one. A demo sample export is still 200 in 0.13 s.
- Not verified:
  - no real GCS, Cloud Tasks or OIDC call was made;
  - the real `tasks_v2.CreateTaskRequest` was never built (gRPC is blocked here);
  - the reviewer did sign a real V4 URL offline with a throwaway service-account key, and it was valid (`X-Goog-Expires=900`, the disposition encoded).

Phase 4 added:
- **T018** (contract):
  - live 200 xlsx attachments (an upload and both samples);
  - 401, 404, 422, and 409 ×3;
  - `exportAuditWorkbook` parity, including the 307 headers. The live 307 is T028.
- **T019** `tests/unit/test_excel_exporter.py` (52, DB-free; the workbooks are built from spreadsheets audited by the real engine).
- **T020** integration:
  - caching under `{job_id}.export.xlsx`, and a rebuild when that file is evicted;
  - the build runs in `worker_slot`;
  - the dashboard quotes the cached report;
  - the cache is invalidated by a new report, including one written during a build;
  - an in-slot recheck, and a failed cache write;
  - a source file that is gone;
  - both samples exported without their files on disk;
  - BOLA ×3 and 409 ×3.
- **T021** `services/excel_exporter.py`:
  - **`build_highlighted_audit_workbook(source, ExportContext)`**: openpyxl write-only; clean rows stream as plain values, and parsed rows are freed as they are written.
    - *Executive KPI Dashboard*: a `#0F172A` banner, the metadata, tables for severity (with fills), class and Benford, then the executive summary, exposure, report source, remediation actions and key patterns.
    - *Highlighted Audited Data*: the source is re-read with the engine's `_load_csv`/`_load_xlsx` within the standard caps, so `row_index` is worksheet row `row_index + 1`. Headers are `#1E293B`, bold white.
      - Cell findings: the fill and border of their highest severity, and one comment listing every finding on the cell, by severity.
      - Row findings (duplicates): tint the whole row, noted on its first cell.
      - Column findings (Benford): a medium border and a comment on the header.
    - *Anomaly Findings Log*: `FINDINGS_HEADERS`, the severity filled, an A2 freeze and an auto-filter.
  - **No formula cell is ever written.** Text that `is_formula_injection` flags is written `'`-prefixed with `data_type="s"`, in every sheet. Excel error literals stay text. XML-illegal control characters are dropped.
  - **`sanitize_export_filename`**: an NFKD ASCII stem limited to `[A-Za-z0-9._-]`, at most 120 characters, with a `spreadsheet` fallback, plus `_audit_report.xlsx`.
  - **`export_audit_workbook_for_user`**:
    1. 404, then 409.
    2. The cached `export_storage_key`.
    3. Else the job's data is read, and the connection released.
    4. In `audit_service.worker_slot()`: re-check the cache, then the source (storage, or `demo_seed.SAMPLE_AUDITS` for samples), then the build in `to_thread`.
    5. Save the workbook. Record the key only if `executive_report_generated_at` is unchanged since step 3.
- **T022** `GET /audits/{job_id}/export` (`exportAuditWorkbook`): `response_class=Response`. A 200 with `Content-Disposition`. The 307 is declared only. CORS now exposes `Content-Disposition`.
- **`executive_report_service` changes:**
  - `metadata_summary_of` and `cached_report` are now public, and shared with the exporter.
  - Writing a report clears `export_storage_key`.
  - Generation uses `report_worker_slot()`.
- **T023**:
  - `authApi.requestResponse` (the error handling, without JSON parsing).
  - `auditApi.downloadAuditExport(token, jobId, fallbackFilename)`: a 120 s timeout, follows redirects, saves the blob via an `<a download>`, and revokes the object URL after 10 s.
  - `auditExportFilename`.
- **T024** `WorkspacePage.tsx`, for COMPLETED jobs:
  - `ExportWorkbookButton`: keyed per job, shows "Preparing the workbook…" with `aria-disabled`, ignores repeat clicks, shows an error alert, and has a mounted guard.
  - `ExecutiveReportPanel` is wired through `authorizedRequest`.
  - The lifecycle live region is now named "Audit status".
- **T025**: 7 new tests in `WorkspaceAuditFlow` (`routeFetch` answers any `.../executive-report` with the fixture), plus `tests/auditExport.test.ts` (11).
- Unrelated fix (`dfe807d`): `SlidingWindowRateLimiter.hit` returned `window + 1` for about 0.1% of monotonic clock readings (float rounding), which made a rate-limit unit test flaky.
- Environment: Smart App Control now blocks mypy's compiled `.pyd`. The venv's mypy 2.4.1 was reinstalled from source: `uv pip install --python .venv\Scripts\python.exe --reinstall-package mypy --no-binary mypy "mypy==2.4.1"`.

Phase 4 gates:
- Backend: 1389 tests pass (1 POSIX-only skip); ruff, format and mypy are clean.
- Frontend: 206 tests pass; eslint and tsc are clean; no `act()` warnings. The `act()` warning the kickoff mentioned did not reproduce, before or after this work.
- Quickstart Scenario 2 was run with curl against live uvicorn:
  - the Q3 sample export returned 200 in 0.15 s (0.01 s cached), with the documented filename;
  - row 123's `=HYPERLINK(...)` is `'`-prefixed text with `data_type "s"`;
  - 0 formula cells, 12 comments, a 14-row log, an A2 freeze, and `A1:G15` filtered.
- No browser pass: the Playwright MCP needs Chrome, and installing `playwright-core` was denied in this session.


Phase 3 added:
- **T010** `tests/contract/test_executive_reporting_openapi.py` (23): live 200 (own job, `force=true`, both samples), 401, 404, 409 ×3, 422 (malformed id, `force=maybe`/`2`), 429 + `Retry-After` against the 003 contract; generated `getExecutiveReport` parity, the four `Executive*` schemas, the 003 copy byte-identical to the canonical spec, no `LLMExecutiveSynthesis` in `/openapi.json`.
- **T012** `tests/integration/test_reporting_and_export_endpoints.py`: caching, `force=true`, the generation budget (`limited_client`: 2/h; misses and forced calls count; cached reads, 404s and 409s do not; per IP; independent of the upload limiter), demo samples (one shared cache across demo sessions), BOLA, 409 ×3, expired demo, fallback, clean CSV. No test asserts an exposure amount. The 409 detail is "Audit job has not completed processing yet."
- **agy's exposure ruling** (2026-11-06, `18b5750`, option b): the first NUMERIC column left to right whose `_header_tokens` hit `MONETARY_TOKENS` and miss `MONETARY_EXCLUSION_TOKENS` (so `invoice_amount`, `amount_due` qualify). Exposure = Σ `abs(details["value"])` (else the parsed `observed_value`) over that column's OUTLIER_IQR/OUTLIER_MODIFIED_ZSCORE findings, once per row, `round(…, 2)`. Duplicates add nothing on their own. `exposure_column` is kept on clean audits. Currency comes from the tokens `eur/gbp/brl/usd` or the symbols `€ £ r$`, else USD.
- **T011** `tests/unit/test_executive_report_service.py` (108, DB-free). **T013** `check_executive_report_rate_limit(request)` + `app.state.executive_report_rate_limiter` (unit tests in `tests/unit/test_executive_report_rate_limit.py`).
- **T014** `services/executive_report_service.py`:
  - `ReportFinding`/`ReportContext` (plain data for the worker thread), `FinancialExposure`, `select_exposure_column`, `infer_currency`, `compute_financial_exposure`. It imports the engine's private `_header_tokens`/`_parse_number` (agy: do not modify `statistical_engine.py`).
  - `LLMExecutiveSynthesis` (+ `LLMSeverityBreakdown`, `LLMKeyPattern`, `LLMRemediationAction`) carries data-model §2.2's bounds, plus `total_anomalies`/`severity_breakdown` so they can be overwritten. The SDK keeps the bounds when it converts the schema (checked offline with `_transformers.t_schema`). No live Vertex AI call has been made.
  - `VertexAIAdvisor.synthesize`: `genai.Client(vertexai=True, project, location, http_options=HttpOptions(timeout=15000))` (milliseconds); `temperature=0.0`, `top_p=0.95`, `max_output_tokens=2048`, JSON mime type, `response_schema=LLMExecutiveSynthesis`, `system_instruction=EXECUTIVE_ADVISOR_SYSTEM_PROMPT` (plan.md, verbatim).
  - Retries: up to `VERTEX_MAX_RETRIES` attempts on APIError 429/503/504 and `httpx.TimeoutException`, sleeping 0.5 s, 1.0 s, … + jitter < 0.25 s. Other errors, a client that cannot be built (no ADC), and malformed or out-of-bounds output go straight to the fallback (no retry). The SDK itself does not retry (`retry_options=None`). `enabled` = `VERTEX_AI_ENABLED` and a non-blank `GCP_PROJECT_ID`.
  - The user prompt is JSON: audit facts, deterministic figures, column profiles, Benford results and the top 20 findings (`PROMPT_FINDINGS_LIMIT`), introduced as untrusted data.
  - `reconcile_synthesis` overwrites `total_anomalies`, the breakdown and every pattern's `anomaly_count`, drops patterns of absent classes and columns not in `sanitized_headers`, and caps the list at 10.
  - `build_deterministic_fallback_report`: one pattern per class present (severity = highest persisted, else a per-class default; columns = persisted, or `key_columns_used` for DUPLICATE_PARTIAL), ordered by severity; one action per control area, ordered IMMEDIATE → MEDIUM_TERM. Clean audits get an attestation and one MEDIUM_TERM action. The fallback fits `LLMExecutiveSynthesis`'s bounds.
  - `get_or_generate_executive_report`: 404 → 409 → cache hit (`model_validate(job.executive_report)`) → rate limit → findings in `REPORT_ORDER` → `report_worker_slot()` (T017b; was `worker_slot()`) + `asyncio.to_thread(generate_executive_report)` → `model_dump(mode="json")` and `generated_at` written to the job (clearing `export_storage_key`), committed on the request session.
- **T015** `GET /audits/{job_id}/executive-report` (`getExecutiveReport`, `force: bool = False`); the limit is enforced in the service, not as a route dependency.
- **T016** `getExecutiveReport(token, jobId, { force })`: `?force=true` only when forced; 120 s timeout (slot wait + up to 3 × 15 s Vertex attempts).
- **T017** `components/ExecutiveReportPanel.tsx`:
  - Props: `jobId` and a stable `loadReport(jobId, { force })` (for `authorizedRequest`, wired in T024).
  - Loads on mount (`force=false`). States: loading, a failed first load ("Try again"), and "Regenerate report" (`aria-disabled`, `aria-busy`, refusals in an alert, the old report kept). Late replies for a previous job are dropped.
  - The exposure is a serif figure over a double rule (a ledger's carried total), formatted with `Intl` currency, or the bare code if Intl rejects it.
  - Also shows the four severity counts, risk patterns (ruled list), the remediation plan (`<ol>`, priority in words) and a model or rules-engine credit with the UTC time.
  - 15 tests in `tests/ExecutiveReportPanel.test.tsx`; the `executiveReport()` fixture is in `tests/auditFixtures.ts`.

Phase 3 review (reviewer subagent, `40c1edc..02ecf52`): no critical findings. Fixed:
- **Important 1** (`6990331`): a request commits (releasing its connection) before waiting for `worker_slot()`, and a non-forced request re-reads the cache inside the slot. When a concurrent request cached the report meanwhile (another tab, StrictMode's double effect, two demo sessions on one sample), that report is returned and the token refunded (`SlidingWindowRateLimiter.refund`, `refund_executive_report_rate_limit`). The connection is also released during generation; the result is stored with an UPDATE. Mutation-tested (refund, in-slot recheck, release).
- **Important 2, structured part**: each pattern takes its class's highest persisted severity (else `_ClassGuide.default_severity`), only the model's first pattern per class is kept, and classes the model left out get their deterministic pattern. The credit in the panel now says the narrative is the model's and the counts, severities and exposure are computed. Numbers inside the prose are still unchecked (§8, for `agy`).
- **Important 3**: FORMULA_INJECTION payloads are withheld from the prompt (`[formula payload withheld: N characters]`); other observed values are cut to `PROMPT_OBSERVED_VALUE_LIMIT` = 64 characters.
- **Important 4**: models with "flash" in the name get `ThinkingConfig(thinking_budget=0)` (thinking tokens count toward `max_output_tokens`); an invalid output logs `finish_reason`. Unverified without a live call.
- **Minor 5–7**: the fallback no longer raises `IndexError` for a summary without class counts; any unexpected error on the Vertex path falls back instead of a 500; a cached payload that no longer validates is a cache miss.
- **Minor 8–10** (`747de17`): regenerations are tracked per job; a reply never replaces a newer report of the same load (`keepNewest`); one `role="status"` region is mounted from the start and announces loading, "Regenerating the report…" and "Report regenerated."; `aria-busy` was removed. Both guards mutation-tested.

Phase 3 gates (after the review fixes): 1274 backend tests pass (1 POSIX-only skip), ruff/format/mypy clean; 188 frontend tests, eslint/tsc clean. Prettier is not configured (30 existing files differ), so it is not a gate.

Flaky test (pre-existing, environmental): the FAILED-job tests in `test_audit_endpoints.py` that assert an empty upload dir fail about 1 in 6 module runs. An upper-case `<UUID>.CSV.tmp` / `.XLSX.tmp` appears beside the deleted upload. The app never writes `*.tmp` (it writes `.<random>.part` and renames it), so another process creates it, most likely antivirus scanning `%TEMP%`. The test has not been changed.

Phases 1–2 added:
- **T001**: `google-genai`, `google-cloud-storage`, `google-cloud-tasks`, `google-auth` (+ `uv.lock`). Only `google.cloud.storage` lacks type information (mypy override); import its names directly (`from google.cloud.storage import Client`). Side effects: `websockets` 17.3 → 16.1.1 (capped by `google-genai`), and `cryptography` is now installed, which makes PyJWT's key annotations concrete (`test_security.py` forges its alg=none token with `key=""`).
- **T002/T003**: the 13 feature 003 settings in `Settings` and `.env.example` (`VERTEX_MAX_RETRIES` 1–10, `GCS_SIGNED_URL_EXPIRE_SECONDS` 1–3600); `test_config.py` pins defaults, bounds and `.env.example` parity.
- **T004**: `AUDIT_JOB_NOT_COMPLETED`, `AUDIT_REPORT_RATE_LIMITED` in `ErrorCode` (canonical order). `test_audits_openapi.py` now validates against the 002 contract copy and checks it is the exact 001 + 002 subset of the canonical spec; the generated `/openapi.json` must declare every 002 operation and only canonical ones. Whole-API parity returns with T032.
- **T005/T006**: `AuditJob.executive_report` (JSONB, `none_as_null`), `executive_report_generated_at`, `export_storage_key` (VARCHAR(512)); migration `0003_exec_report_export` (revises `0002`; data-model.md's `0002_audit_jobs_anomalies` id does not exist). The dev DB is at `0003_exec_report_export`.
- **T007**: `ExecutiveSeverityBreakdown`, `ExecutiveKeyPattern`, `ExecutiveRemediationAction`, `ExecutiveReportResponse` in `schemas/audit.py` (no `Field` bounds; data-model.md lists min/max lengths the spec does not declare).
- **T008**: `executive_report` is deferred on list/status/report queries; `get_audit_job_for_user(..., with_report=False)`. `process_audit_job` keeps the upload of a COMPLETED job and deletes it only when the job does not complete.
- **T009**: frontend `Executive*` types, the two error codes in `ErrorCode`/`KNOWN_ERROR_CODES`, and `describeError` wording for both (the rate limit keeps the Retry-After wait).
- Unrelated fix: the 001 refresh-race tests issued tokens at the fixed `NOW` (2026-10-30), which expired on 2026-11-06 12:00 UTC; they now issue on the real clock.

Gates: 1087 backend tests pass (1 POSIX-only skip), ruff/format/mypy clean; 164 frontend tests, eslint/tsc clean. No reviewer subagent has looked at Phases 1–2.

**Feature 002 (`specs/002-spreadsheet-audit-engine/`, branch `feat/002-spreadsheet-ingestion`): all tasks done, T001–T043. Phase 6 / Polish is T040–T043 plus `agy`'s two Phase 5 nits (`60aa3a2`, `02e7d7d`, `bf026a9`, review fixes `8cb4e79`). `agy` approved Phase 5 (0 blockers) on 2026-11-05. Next: `agy`'s sign-off on Phase 6. The four post-T029b items `agy` filed as "Phase 6 hardening" (§8) have no task in `tasks.md` and were not implemented; they need tasks from `agy`.**

Phase 6 added:
- **`agy` nits**:
  - "Check again" (shown after polling gives up) now checks at once. A `checkNow` state sets the next poll's delay to 0 and is cleared by each reply and by `restartPolling`; polling then resumes every 1.5 s.
  - `WorkspaceAuditFlow` advances fake timers through `advance(ms)`, which wraps `vi.advanceTimersByTimeAsync` in `act()` and moves 250 ms per scope (`ACT_STEP_MS`). React runs effects only when an `act()` scope ends, so one long scope allows a single poll, and 1.5 s scopes let a 1 s interval pass (review finding, mutation-tested).
  - No act() warnings reproduced locally before or after.
- **T040**:
  - New whole-API parity tests in `test_audits_openapi.py`:
    - exact operation set;
    - per operation: operationId, tags, security, JSON and multipart request bodies, parameters, response codes, content and headers;
    - exact component-schema set (plus `ErrorCode`);
    - security schemes;
    - the 002 contract copy byte-identical to the canonical spec.
  - Not compared: prose, `info.description`, the top-level `tags` descriptions, `servers` and `info.contact`. Mirroring `servers` would make the deployed Swagger UI target them.
  - The tests found that the four 429s (register, login, demo, upload) did not document `Retry-After`. `app/api/v1/responses.py::rate_limited_response` now declares it as an integer header.
  - `normalize_schema` sorts `required` only when it is a list, and keeps every key of a `properties` map (a field named `description` was dropped before).
- **T043**:
  - The test harness (`conftest.py`, `test_migrations.py`) and `.env.example` now use `127.0.0.1:5432`. Compose binds IPv4 loopback only, and on Windows `localhost` tries `::1` first and waits ~2 s per new connection (asyncpg: 2,072 ms vs 6 ms). The full suite went from 13 min 10 s to ~37 s.
  - A live uvicorn with a `localhost` `DATABASE_URL` showed a ~2 s status poll whenever its pool opened a connection (a poll overlapping a running audit).

Phase 6 gates: 1041 backend tests pass (1 POSIX-only skip), ruff/format/mypy clean; 153 frontend tests, eslint/tsc clean.

Quickstart Scenarios 1–3 were run as written with curl against live uvicorn + Postgres on `127.0.0.1` (script in the session scratchpad); all 30 checks passed:
- **Scenario 1:** 202 in 0.04 s; spoofed `MZ` → 422 `AUDIT_FILE_INVALID`; a 6 MB demo upload → 413 `AUDIT_FILE_TOO_LARGE`.
- **Scenario 2:** COMPLETED 63×7 with 12 anomalies covering all 7 types; slowest poll 17 ms; the formula value is neutralized.
- **Scenario 3:** the demo list has its own upload plus 2 samples; a standard user gets 404 `AUDIT_JOB_NOT_FOUND` for the demo's job and for a sample, on both the status and report paths.

SC-003: 200 polls of a completed job had p95 8–9 ms, and first polls right after an upload took 9–25 ms. Through `localhost`, curl adds ~210 ms (happy-eyeballs) and httpx ~2 s per connection.

Phase 6 was reviewed by a reviewer subagent: no critical findings. The Important item (act step size) and minors #2 (prose-named properties) and #4 (exclusion comment) are fixed in `8cb4e79`. Minor #5 needs no fix: `checkNow` stays set if its request is cancelled by hiding the tab, so the check runs at once on return. The Playwright MCP / browser pass was not repeated in Phase 6 (the only UI change is the "Check again" timing, covered by vitest).

`agy`'s Phase 5 kickoff named some paths differently from `tasks.md` (`tests/api/...`, `frontend/src/api/auditApi.ts`, `frontend/src/__tests__/...`, `specs/002-spreadsheet-auditing/`). The builder followed `tasks.md`: `backend/tests/{contract,integration}/`, `frontend/src/services/auditApi.ts`, `frontend/tests/`.

Phase 5 added:
- `services/demo_seed.py`:
  - Two read-only sample audits: `Q3_2026_Accounts_Payable_Ledger.xlsx` (362×8, 14 findings, Benford VIOLATION χ²=329.93 from invoices split under a $5,000 approval limit) and `FY2026_Travel_Expense_Reimbursements.csv` (422×8, 11 findings, Benford CONFORMS χ²=6.84).
  - The spreadsheets are generated from fixed `random.Random` seeds (one-decade log-uniform amounts, so only the planted outliers pass Tukey's fences) and audited by the real engine. Between them they cover all 7 anomaly types.
  - Job ids are `uuid5(SAMPLE_NAMESPACE, filename)`; anomaly ids are `uuid5(job_id, rank)`. Inserts use `ON CONFLICT DO NOTHING`; a job and its anomalies commit together.
  - `ensure_demo_sample_audits(session)` runs on every demo read. Usually it is one PK count; when samples are missing it builds them (cached per process, `to_thread`) and commits the request session.
- `audit_service`:
  - `list_user_audit_jobs`, `get_audit_job_for_user(..., with_summary=False)` and `get_audit_report_for_user`.
  - Visibility is `_visible_to(user)`: own jobs, plus `is_sample` for demo users. Anything else is 404 `AUDIT_JOB_NOT_FOUND` ("Audit job not found.").
  - The list and status queries `defer` `metadata_summary` and `key_columns`.
  - `REPORT_ORDER` mirrors `statistical_engine._rank_key`: a severity `case()`, `row_index NULLS FIRST`, `column_name COLLATE "C" NULLS FIRST`, `anomaly_type COLLATE "C"`, then `id`.
  - `total_anomalies` is the filtered persisted count; `metadata_summary` keeps the dataset totals. A non-COMPLETED job's report has `metadata_summary=None` and no anomalies.
- `endpoints/audits.py`: GET `/audits` (`listAuditJobs`, no 422), `/audits/{job_id}` (`getAuditJobStatus`) and `/audits/{job_id}/report` (`getAuditJobReport`; `limit` 1–1000, default 100; `offset` ≥ 0). Declaring 422 as `ErrorResponse` replaces FastAPI's default.
- Frontend:
  - `services/auditApi.ts`: `listAuditJobs`, `getAuditJobStatus`, `getAuditJobReport(token, id, {anomalyType, severity, limit, offset})`.
  - `components/auditLabels.tsx`: labels, `SeverityBadge`, `SampleBadge`, and `Breakable` (`<wbr>` after `_`, `-`, `.`).
  - `components/BenfordChart.tsx`: HTML/CSS bars for the observed share, ink ticks for Benford's expectation, hover/focus labels per digit, and a `<details>` digit table.
  - `components/AnomalyTable.tsx`: type/severity selects and paging (`aria-disabled`, `aria-live` range).
  - `pages/WorkspacePage.tsx` (`AuditWorkspace`):
    - The list is loaded on mount and the newest job is auto-selected; uploads are prepended and selected.
    - Status polling runs every 1.5 s while PENDING/PROCESSING. Failures back off ×2 up to 30 s. It pauses while the tab is hidden and gives up after 5 min with "Check again".
    - The report is keyed by job, filters and offset (25 per page), so stale responses are dropped.
    - The report shows figures, severity counts, Benford charts, the column profile and findings.
  - `--color-alarm` (#f6d6d1) was added for HIGH badges.
- Tests:
  - Backend: contract (US3 responses, parameters, components), integration (polling, reports, filters, paging, code-point order, BOLA ×4 on both paths, seeding, expired demo, deferred summary), and `tests/unit/test_demo_seed.py`.
  - Frontend: `auditApi`, `BenfordChart`, `AnomalyTable`, `WorkspaceAuditFlow` (fake timers with `shouldAdvanceTime`) and `tests/auditFixtures.ts`.
  - `WorkspaceAuditFlow.routeFetch` routes by `METHOD url` and ignores the query string. It answers `GET /audits` with an empty list by default, because the workspace lists audits on open. `AuthFlow` call counts now count auth calls only.

Phase 5 gates: 1025 backend tests pass (1 POSIX-only skip; 945 before Phase 5), ruff/format/mypy clean; 153 frontend tests, eslint/tsc clean. An Edge Playwright script (`playwright-core` in the scratchpad, `channel: "msedge"`) ran against live uvicorn + Vite + Postgres and passed 11 of 12 checks:
- the demo shows both samples, with the newest auto-selected;
- conforming and deviating Benford charts render;
- the type filter works and the neutralized formula value is shown;
- an upload is polled to COMPLETED with 12 findings;
- keyboard selection works;
- there is no horizontal scroll at 390px;
- a standard user gets 404 for a sample (11 ms).

The one failure is the known favicon 404 (§8). Quickstart Scenarios 2 and 3 are covered by that script, but were not run as written with curl. Phase 5 was reviewed by a reviewer subagent: no critical findings. The fixes are in `e85a854`: the two Important items (one failed poll stopped polling; unbounded polling that ignored visibility) and minors #3, #7, #8 and #10. The rest is listed in §8.

T029b (`agy`'s six post-Phase 4 rulings) added:
- **Column caps**: `MAX_COLUMNS_STANDARD=100`, `MAX_COLUMNS_DEMO=50` (demo ≤ standard validated). `audit_spreadsheet(..., max_columns=100)` fails in `_collect` as soon as one row's used width exceeds the cap, before padding or profiling: "Spreadsheet exceeds the maximum allowed column limit of {n:,} columns for standard accounts." / "... demo sessions.". The worker passes the tier's cap.
- **Inferred keys**: `_is_inferred_key` = identifier token, no `TEMPORAL_TOKENS` token, type not DATETIME/BOOLEAN/EMPTY, no fractions. No fallback. The reference ledger now infers `["invoice_id", "vendor_code"]`. Caller keys are not filtered.
- **Benford**: ineligible (`INSUFFICIENT_SAMPLE_SIZE`, no finding) when < 30 positive values, when the header has an identifier or temporal token, or when the positive values are an arithmetic sequence (row order, or sorted unique values when ≥ 90% unique; `np.allclose`, non-zero step).
- **XLSX formulas**: the workbook is read twice (`data_only=False` and `True`) and zipped cell by cell (`_xlsx_cell`). Dangerous formulas (`file_validator.is_dangerous_xlsx_formula`) keep their text → CRITICAL. Benign formulas use the cached value; with none cached they become `_InertText` (a `str` subclass that `_is_formula` skips; profiled as text). Text cells starting with `+`/`-`/`@` are still flagged; text starting with `=` only when dangerous. CSV is unchanged (every trigger is CRITICAL).
- **Worker**: `AUDIT_WORKER_CONCURRENCY` defaults to 1.
- **CSV delimiter**: `csv.Sniffer` on the first 4,096 characters, `,;\t`, comma fallback. Only the sniffed *delimiter* is used, not the whole dialect: a quote-free sample makes the Sniffer set `doublequote=False`, which splits later `"He said ""hi"", ok"` fields (pinned by a test).

T029b gates: 934 backend tests pass (1 POSIX-only skip), and ruff, ruff format and mypy are clean. A 50k × 25 XLSX with a formula column audits in about 10 s (read twice), so the 100k cap stays within SC-002. The frontend was not touched.

The post-T029b review (reviewer subagent, `b890726..6077fb8`) found nothing critical; its fix commit (`[Review]`) adds:
- **Single XLSX read without formulas**: `_has_formula_elements` streams every `.xml` part of the zip (1 MiB chunks, regex `<(prefix:)?f`) and the `data_only=True` view is opened only when a formula exists. A missed formula is still classified by `_xlsx_text`, so dangerous ones stay CRITICAL. 100k × 25 formula-free: 31.4 s → 17.9 s (16.9 s before T029b).
- **Wide padded rows**: `_xlsx_rows(..., max_columns=)` cuts a row to `max_columns + 1` cells when every stored cell past them is blank (`_has_value_past` visits only non-`None` cells via `itertools.compress`). A row with a value further right is kept whole and `_collect` fails it. 2,000 rows with a styled empty XFD cell: 3.55 s → 0.61 s. The two views are zipped with `strict=True` and a per-row width check.
- `sh` and `bash` added to the command vectors (research §3 lists them; `pwsh` stays).
- The Benford sequence check uses `np.allclose(..., atol=0.0)`, so float noise in a constant column is not a "sequence".

Review-fix gates: 945 backend tests pass (1 POSIX-only skip), and ruff, ruff format and mypy are clean. The frontend was not touched.

Phase 4 added:
- `services/statistical_engine.py`: `audit_spreadsheet(content, file_format, *, max_rows, is_demo, key_columns, max_persisted_anomalies) -> AuditOutcome`. It is pure and synchronous, uses `csv` + openpyxl (read-only, `data_only=False`, `reset_dimensions()`) rather than pandas, and raises `SpreadsheetAuditError` with user-safe text.
  - Rows: the header is the first non-blank row; blank rows are skipped and not counted; `row_index` is the 1-based data row.
  - Missing values: pandas' default `na_values` count as missing. An EMPTY column gives one column-level MISSING_VALUE.
  - Statistics: Benford, IQR and Modified Z (with the zero-MAD fallback) follow research §4 exactly.
  - Partial-duplicate keys: caller names match sanitized, then raw headers. The fallback is identifier header tokens, excluding NUMERIC columns with fractions (the builder's reading of "non-float"). The check runs only when 1 ≤ keys < columns.
  - Findings are streamed into exact counters plus `heapq.nsmallest` (the cap). Observed values are cut to 500 chars and neutralized; `duplicate_row_indices` is capped at 100. DUPLICATE_PARTIAL has `column_name=None`, with the keys in `details`.
  - The golden test pins `sample_data/demo_ledger_anomalies.csv`: 12 findings, χ²=42.5993. Q1 is 2047.87; the T003 commit message's 2047.875 was a typo.
- `audit_service.process_audit_job(job_id)`:
  1. Takes `worker_slot()`, a per-loop `Semaphore(AUDIT_WORKER_CONCURRENCY)`.
  2. Claims the job with a conditional UPDATE PENDING→PROCESSING in a short session, then closes that session.
  3. Reads the upload and runs the engine in `asyncio.to_thread`.
  4. Writes COMPLETED, or FAILED with a user-safe message, in fresh sessions. A cancellation is marked FAILED under `shield` and re-raised. A DB error during the claim leaves the job PENDING.
  5. Deletes the upload in `finally`.
  It uses `get_sessionmaker()`; there is no `get_session_factory`.
- `POST /api/v1/audits` calls `background_tasks.add_task(audit_service.process_audit_job, job.id)`.
- Tests:
  - `conftest.db_session` monkeypatches `app.services.audit_service.get_sessionmaker` so worker sessions share the rolled-back test connection.
  - httpx's ASGI transport returns only after background tasks finish, so jobs are already processed when the upload response arrives.
  - US1 tests that inspect a PENDING job use the `paused_worker` fixture.

Phase 4 gates: 811 backend tests pass (1 POSIX-only skip), and ruff, ruff format and mypy are clean. A live upload to `uvicorn` + Postgres returned 202 in 0.25 s and the job completed with 63×7 and 12 anomalies; a blank-row CSV ended FAILED with "The spreadsheet has no data rows."; the upload dir was empty afterwards. Engine timings (no tracemalloc): 0.5 s for 10k×7 and 8.2 s for 100k×25 (SC-002 is < 45 s). Quickstart Scenario 2 itself needs the Phase 5 GET endpoints. Phase 4 was reviewed by a reviewer subagent: C2, I1, I2, I3, I5 and the streaming half of C1 are fixed in `d443d8f`; the rest is listed in §8. The frontend was not touched.

T022b added three things:
- The formula exemptions below.
- `AuditJob.key_columns`: `JSONB(none_as_null=True)`, nullable, added in place to migration `0002`. `audit_service.parse_key_columns` splits the form field on commas, trims, drops empties, and returns `None` when nothing is left. The value is stored as SQL `NULL`, not JSON `null`.
- A `StarletteHTTPException` handler in `create_app()`: malformed multipart (400), 404 and 405 now return `ErrorResponse` with `error_code="VALIDATION_ERROR"` (the code `agy` chose), and `exc.headers` (e.g. `Allow`) is kept.

T022b gates: 704 backend tests pass (1 POSIX-only skip), and ruff, ruff format and mypy are clean. The frontend was not touched.

Phase 3 added `POST /api/v1/audits` (`createAuditJob`, 202 `AuditJobResponse`):
- `services/file_validator.py`:
  - `validate_uploaded_spreadsheet` reads the upload in 64 KiB chunks up to the tier cap and returns 413 `AUDIT_FILE_TOO_LARGE` past it.
  - It then checks, in a worker thread: the extension of the sanitized basename; for CSV, magic bytes and C0 control bytes in the first 4 KiB, plus a header row and a data row; for XLSX, the `PK\x03\x04` signature, `[Content_Types].xml` and `xl/worksheets/sheet*.xml`, and declared uncompressed size ≤ 250 MiB. Any failure is 422 `AUDIT_FILE_INVALID`.
  - It also holds `sanitize_filename`, `sanitize_headers`, `is_formula_injection` and `neutralize_formula_value`. `sanitize_headers` is case-preserving `_2`/`_3` dedup in linear time, with a `column_{i}` fallback, `'`-prefixed formula headers (domain.md) and 255-char names. Signed numbers and currency (`-$1,200.00`, `+12.5%`, also with whitespace after the sign: `- 125.50`) and lone `-`/`+` zero-balance placeholders (also whitespace-padded) are exempt from formula detection (T022b); `--125`, `-2+3`, `- cmd` are flagged.
- `core/upload_guard.py`: `UploadBodySizeGuard` answers `POST /api/v1/audits` with 413 before multipart parsing once Content-Length, or the streamed bytes, exceed the standard cap + 64 KiB. FastAPI spools the whole form before any dependency runs, so this is the only pre-auth bound.
- `enforce_audit_upload_rate_limit`: 20/h/IP, every attempt counts, `app.state.audit_upload_rate_limiter`.
- `audit_service.create_audit_job`: validates, saves under `upload_key`, then commits the PENDING job. The file is deleted if the commit fails.
- `deps.get_upload_storage`.
- `tests/contract/openapi_helpers.py`: shared by both contract modules.
- Frontend: `services/auditApi.ts` (`uploadAuditSpreadsheet`, 120 s timeout; `authApi` now exports `requestJson(url, init, timeoutMs)`), and `components/AuditUploadForm.tsx`. The form, mounted in `WorkspacePage`, has a drop tray, a file picker, the tier badge, optional key columns, client-side type and size pre-checks, and goes through `authorizedRequest`. `TextField` gained `type="text"` and `maxLength`.

Gates: 661 backend tests pass (1 POSIX-only skip), 119 frontend tests, ruff/format/mypy/eslint/tsc clean. Quickstart Scenario 1 was run with curl against live `uvicorn`: 202 in 0.26 s, 413 for 6 MB demo, 422 for `MZ`, and 413 in 0.23 s for an unauthenticated 30 MB body. An Edge Playwright script passed 11/11: keyboard focus, upload, 422 alert, client-side 6 MB refusal, drag-and-drop, no horizontal scroll at 390px. The Playwright MCP still needs Chrome. Phase 3 was reviewed by a reviewer subagent: no critical findings; the body-size, quadratic-dedup, event-loop and cleanup-test findings are fixed.

Phase 2 summary: T005–T012 (`4c315ca`..`a836000` + review fix `b4ffd62`). Phase 2 added: 9 audit settings in `Settings` (`LOCAL_UPLOAD_DIR` defaults to `<OS temp>/uploads`; demo caps may not exceed standard caps); four `AUDIT_*` codes in `ErrorCode` (canonical enum order); `AuditJob`/`Anomaly` models whose enum columns are VARCHAR + CHECK built from `Literal` aliases (`AuditFileFormat`, `AuditJobStatus`, `AnomalyType`, `AnomalySeverity`, reused by `schemas/audit.py`) and `ck_audit_jobs_sample_ownership` (sample ⇔ `user_id IS NULL`); migration `0002` (applied to the dev DB); `schemas/audit.py` (JSON-Schema parity with the spec is unit-tested); `services/storage_service.py` (`LocalStorageProvider` keyed only by `upload_key(job_id, format)` = `<uuid>.csv|.xlsx`, atomic 0600 writes; `GCSStorageProvider` is a stub raising `NotImplementedError`, returned for staging/production); `frontend/src/types/audit.ts` + `AUDIT_*` in the frontend `ErrorCode` and `authApi`'s `KNOWN_ERROR_CODES`. Gates: 522 backend tests pass (1 POSIX-only skip), 107 frontend tests, ruff/format/mypy/eslint/tsc clean. Phase 2 was reviewed by a reviewer subagent (no critical; the CHECK-parity and `sql_in` quoting findings are fixed in `b4ffd62`).

Phase 1 summary: T001–T004 (`af0ef3e`, `e40e4d1`, `fa2a55a`, `0ad95ad` + fix `[T003]`). Added pandas 2.3.3 / numpy 2.5.4 / openpyxl 3.1.5 / python-multipart 0.0.33 (+ pandas-stubs; mypy ignores missing imports for `openpyxl.*` only), upload/worker defaults in `.env.example`, `/tmp/uploads` (image: quantis-owned 0700; Compose: 256 MiB sticky tmpfs + `LOCAL_UPLOAD_DIR`), and `sample_data/demo_ledger_anomalies.csv`. That CSV's expected findings (Benford χ²=42.5993 on `amount`; IQR + Modified Z outliers at rows 55/56; exact dup row 62; partial dup rows 13/63 under both explicit and inferred keys; missing cells 58–60; formula cell row 61) are listed in the `[T003]` commit messages — turn them into a golden test when the engine lands. Phase 1 was reviewed by a reviewer subagent (no critical issues; both important findings fixed).

Feature 001 history follows.

**Phase: Phase 6 (Polish) complete — 53 / 53 tasks done (T001–T051 + T039a–T039b); feature 001 is implemented.** Phase 6 gates: 390 backend tests, 95 frontend tests, ruff/format/mypy/eslint/tsc clean; quickstart Scenarios 1–3 run against live `uvicorn` + Postgres (all pass). T048 parity (`tests/contract/test_auth_openapi.py`) made `/demo` and `/me` drop their spurious `422` and `TokenResponse.token_type` required. Phase 5 summary follows. All six `/api/v1/auth/*` endpoints now work end to end. `POST /auth/refresh` rotates single-use refresh tokens: the row is read with `SELECT ... FOR UPDATE`, so parallel presentations of one token queue on the lock and only the first wins; the rest get `401 AUTH_TOKEN_REVOKED` (verified by 2- and 8-way concurrent service tests on separate connections, a mutation check that removing the lock lets all 8 succeed, and 8 parallel `POST /refresh` calls against live `uvicorn` + Postgres giving one 200 and seven 401s). `POST /auth/logout` revokes the token and is idempotent (an already-revoked token returns 200 and keeps its first `revoked_at`; an unknown one is `401 AUTH_TOKEN_INVALID`). Neither endpoint needs an access token or is rate limited (not in the spec). In the UI, `AuthContext` exposes `authorizedRequest(call)` (renews once on a 401 and retries once; concurrent 401s share one renewal; a refused renewal ends the session; an unreachable server keeps it; `AUTH_DEMO_SESSION_EXPIRED` ends it without renewing) and `signOut()` (waits for an in-flight renewal, calls `POST /logout` with the newest refresh token, always clears local state). "Sign out" / "End demo session" show a pending label while the call runs. Nothing in the UI calls `authorizedRequest` yet: the first authenticated feature screen should use it instead of passing `session.accessToken` around. Verified: 381 backend tests, 95 frontend tests, ruff/format/mypy/eslint/tsc clean; Edge via a Playwright script (12/12: UI sign-out and demo end call `POST /logout` 200, replaying the token gives `401 AUTH_TOKEN_REVOKED`, keyboard-only sign-out, no horizontal scroll at 390px). The Playwright MCP could not be used this time (it launches Chrome, which is not installed; Edge is). Phase 5 review was a self-review by the builder, not a separate reviewer subagent, and no quickstart scenario was run by hand. `sample_data/` does not exist.

### Repository contents
| Path | What it is |
| :--- | :--- |
| `GEMINI.md` | Architect context (stack table, principles, planned layout, task roadmap). |
| `.specify/` | Spec Kit v1.2.3: constitution, templates, PowerShell helper scripts (`script: ps`), workflow. Default integration is `agy`; `claude` is also installed. |
| `.agents/skills/` | Gemini-side skills: Spec Kit set plus `data-model-architect`, `gcp-infra-iam-spec`, `security-audit-reviewer`, `spec-feature-architect`, `spec-verifier`, `vertex-prompt-engineer`. `.agents/rules` mandates Context7 doc lookups. |
| `.claude/skills/` | Claude-side Spec Kit skills (`speckit-analyze/checklist/clarify/constitution/converge/implement/plan/specify/tasks/taskstoissues`). |
| `specs/` | `domain.md`, `openapi.yaml`, and `001-auth-and-demo-session/`. |
| `backend/` | `app/core/{config,database,security,exceptions,rate_limit}.py`, `app/models/{base,user,refresh_token}.py`, `app/schemas/{user,auth}.py`, `app/services/auth_service.py`, `app/api/{deps.py,v1/{router.py,endpoints/auth.py}}`, `app/main.py` (`create_app()` + module-level `app`), `alembic/` (async env, migration `0001`), `tests/{unit,contract,integration}` (rotation, logout and concurrent-replay service tests are in `integration/test_auth_sessions.py` since they need Postgres; `unit/` stays DB-free) + `conftest.py`/`utils.py` (contract tests validate live responses against `specs/openapi.yaml` with `jsonschema`), `pyproject.toml` (strict ruff/mypy, pytest-asyncio auto mode), `Dockerfile`. |
| `frontend/` | React 18 + TS strict + Vite + Tailwind v4 (`@tailwindcss/vite`) + Vitest/RTL/jsdom, ESLint `strictTypeChecked` (`no-explicit-any`), `Dockerfile` + `nginx.conf` (SPA fallback on 8080). `src/{App.tsx,main.tsx,types/auth.ts,services/{authApi,describeError}.ts,validation/auth.ts,context/AuthContext.tsx,components/{DemoSessionBanner,TextField}.tsx,pages/{LoginPage,RegisterPage,WorkspacePage}.tsx}` with tests in `tests/` (`AuthFlow`, `authApi`, `DemoSessionBanner`, `types`). Tokens are held in memory only (no web storage). |
| `.env.example`, `docker-compose.yml`, `.pre-commit-config.yaml` | Env template; Compose with `postgres:16-alpine`, `quantis-api` (:8000), `quantis-web` (:5173); gitleaks `v8.30.1` + ruff `v0.17.6` hooks (ruff scoped to `backend/`). |
| `.venv/` | Git-ignored; **Python 3.12.15** with `backend[dev]` installed (editable). |

Git history on `main`: governance/tooling, the six Phase 1 setup commits (`a012b76`..`32b7acc`), and the Phase 2 commits (`419581c`..`1a5beca`), the Phase 2 review fixes, two pre-flight commits (422 `ErrorResponse` envelope, `K_SERVICE` guard + `staging` ENV), the Phase 3 commits (T021–T030), the `[Review]` fix commits, and the Phase 4 commits (T031–T039b; `3d93623`..`f9f35a4`, with `agy`'s spec commit `56fdc36` between T039 and T039a), then docs/tooling commits and `0b3ceaf` (post-audit hardening HIGH-02 to LOW-02). The Phase 5 commits are `3bbd022` (T040–T042 Red tests, which fail on their own by design), `6d0725c` (T043–T045), `3bcdeeb` (T046–T047) and the docs sync. Working tree was clean at last sync.

### Feature `001-auth-and-demo-session` — design status
Spec (3 user stories, FR-001–FR-011, SC-001–SC-005), clarifications, research, plan (Constitution check all PASS), data model, quickstart and the 51-task list are all done. Spec status header still says "Draft", though the requirements checklist is fully ticked.

| Phase | Tasks | Done | Content |
| :--- | :--- | :--- | :--- |
| 1 Setup | T001–T006 | 6 ✅ | Scaffold `backend/` + `frontend/`, `pyproject.toml`, `package.json`, `.env.example`, Docker/Compose, pre-commit |
| 2 Foundational | T007–T020 | 14 ✅ | config, DB session, `User`/`RefreshToken` models, Alembic `0001`, `security.py` (tests T013 first), schemas, `get_current_user`, app factory, `conftest.py`, TS types |
| 3 US1 (P1, MVP) | T021–T030 | 10 ✅ | Demo login: Red tests → rate limiter → `create_demo_session` → `/demo` + `/me` → Demo UI |
| 4 US2 (P2) | T031–T039 + T039a–T039b | 11 / 11 ✅ | Register + login (`T031`–`T039`) and post-Phase 4 hardening (`T039a` Red tests → `T039b` Green: rate limits, Argon2id timeout, 422 sanitization) |
| 5 US3 (P3) | T040–T047 | 8 / 8 ✅ | Refresh rotation (row-locked, single use) + idempotent logout: tests → schemas → service → endpoints → 401 interceptor + server-side sign-out |
| 6 Polish | T048–T051 | 4 / 4 ✅ | OpenAPI parity test, backend and frontend quality gates, full test run, quickstart validation |

**Next action (001, done)**: the 404/405 `error_code` question was resolved in feature 002 (T022b: `VALIDATION_ERROR`). `README.md` now holds the setup, test and API summary.

## 7. Contract Digest (verify against `specs/` before coding)

**Endpoints** (all `/api/v1/auth/*`): `POST /register` (201, `UserResponse`, no tokens) · `POST /login` (200 `TokenResponse`) · `POST /demo` (200 `TokenResponse`, rate-limited) · `POST /refresh` (200 `TokenResponse`) · `POST /logout` (200 `MessageResponse`) · `GET /me` (Bearer, `UserResponse`). Tokens travel in JSON bodies, not cookies.

**Entities**: `users` (`id` UUID PK, `email` VARCHAR(255) unique+indexed, `hashed_password` VARCHAR(255), `is_demo` indexed, `created_at`/`updated_at` TIMESTAMPTZ) and `refresh_tokens` (`id`, `user_id` FK CASCADE, `token_hash` VARCHAR(64) unique, `expires_at`, `revoked_at` nullable, `created_at`). `AuditJob`, `Anomaly`, `WebhookLog` are reserved for later features — do not create them in 001.

**Key invariants**
- Email: `strip().lower()` before validation, uniqueness, persistence and lookup.
- Password: 8–128 chars, ≥1 letter and ≥1 digit; `hashed_password` never leaves the service layer or appears in responses/logs.
- Access JWT claims: `sub`, `email`, `is_demo`, `iat`, `exp`, `jti`, `type="access"`; `expires_in` is seconds (900 default).
- Refresh: standard users 7 days; valid iff `revoked_at IS NULL` and `now < expires_at`. Rotation sets `revoked_at` on the old row and inserts the new one in the **same transaction**. Logout sets `revoked_at`.
- Demo users: email `demo-<uuid>@demo.quantis.local`, locked random Argon2id hash, `is_demo=true`. Hard TTL `created_at + 1h` enforced in `get_current_user` and `/refresh`; refresh `expires_at` capped at `user.created_at + 1h`; access token `exp = min(now+15m, created_at+1h)`. Demo users can never use `/login` (explicit `is_demo` check). Sample data is unlocked by the flag/claim, never cloned per login.
- Rate limits: `POST /demo` is 10/hour/IP (`AUTH_DEMO_RATE_LIMITED`); `POST /register` is 10/hour/IP (`AUTH_RATE_LIMITED`); `POST /login` is 10/minute/IP (`AUTH_RATE_LIMITED`); Argon2id semaphore acquisition timeout is `2.0s` (`AUTH_RATE_LIMITED`, `Retry-After: 5`). All use `SlidingWindowRateLimiter` (`max_keys=10_000`, SHA-256-hashed IP; `X-Forwarded-For` first hop on Cloud Run, else `request.client.host`). No Redis.
- Login failures must be non-enumerating (`401 AUTH_INVALID_CREDENTIALS` for unknown email, wrong password, or demo account).
- Error codes: `AUTH_EMAIL_ALREADY_EXISTS`, `AUTH_INVALID_CREDENTIALS`, `AUTH_TOKEN_INVALID`, `AUTH_TOKEN_EXPIRED`, `AUTH_TOKEN_REVOKED`, `AUTH_DEMO_SESSION_EXPIRED`, `AUTH_DEMO_RATE_LIMITED`, `AUTH_RATE_LIMITED`, `VALIDATION_ERROR`. `ErrorResponse` = `{detail, error_code}` for every error including `422` (`VALIDATION_ERROR`, `detail` is a `"<loc>: <msg>; ..."` string with sanitized `string_pattern_mismatch` messages; `ValidationErrorResponse` was removed from the spec).

**Planned layout**: `backend/app/{main.py, core/{config,database,security,rate_limit}.py, models/{base,user,refresh_token}.py, schemas/{auth,user}.py, services/auth_service.py, api/{deps.py, v1/{router.py, endpoints/auth.py}}}`, `backend/tests/{conftest.py, unit/, contract/, integration/}`, `backend/alembic/`; `frontend/src/{types/auth.ts, services/authApi.ts, context/AuthContext.tsx, pages/{LoginPage,RegisterPage}.tsx, components/DemoSessionBanner.tsx}`, `frontend/tests/AuthFlow.test.tsx`. See `plan.md` for the authoritative tree.

## 8. Known Gaps, Gotchas & Open Questions

**Environment**
- Python 3.12 `.venv` is in place. Windows Smart App Control blocks the `python.exe` launcher of any venv made by `uv venv` (os error 4551), so `.venv` was rebuilt on 2026-11-02 with `& "$env:APPDATA\uv\python\cpython-3.12-windows-x86_64-none\python.exe" -m venv --copies --without-pip .venv`, then `uv pip install --python .venv\Scripts\python.exe -e "backend[dev]"`. Run tools as `..\.venv\Scripts\python.exe -m pytest|ruff|mypy` from `backend/`. Node is v24 (spec says 20+, fine); Docker Desktop 29.8.2 must be running for Compose builds.
- No `.env` exists locally. To run `alembic`/`uvicorn` by hand, export `ENV=local`, `DATABASE_URL=postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis` and a random `JWT_SECRET_KEY` (the dev database `quantis` is at migration `0004_tx_batch_evaluations`; demo rows from manual runs are harmless). Use `127.0.0.1`, not `localhost`, both for the database and for API calls (`http://127.0.0.1:8000`). Compose publishes Postgres on IPv4 loopback only, and Windows tries `::1` first: about 2 s per new connection for asyncpg/httpx, and about 210 ms for curl. *For `agy`*: `specs/002-spreadsheet-audit-engine/quickstart.md` (and 001's) still show `localhost` URLs. The upload limiter (20/h/IP) is in memory, so repeated manual runs need a uvicorn restart (or `AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR`).
- Stop dev servers by PID (`Get-CimInstance Win32_Process | Where CommandLine -match 'uvicorn app.main|vite'` then `Stop-Process`). `Get-NetTCPConnection` returns nothing in this environment, so a port check can wrongly look free while a stale `uvicorn` keeps serving old code on :8000.
- The Google Cloud SDK is installed (`C:\Program Files (x86)\Google\Cloud SDK`) and the live smoke tests ran from this host against `quantis-cloud-jvf`. Auto mode refused the builder's own read-only `gcloud run services describe` (2026-12-06): ask the user to run cloud commands (`! gcloud ...`). `google-genai` talks HTTP, so the Smart App Control block on gRPC does not apply.
- Host is Windows; the primary shell is PowerShell. Use PowerShell syntax in docs/commands (`;` not `&&` on PS 5.1, backtick line continuation). Spec Kit scripts are in `.specify/scripts/powershell/`.

**Test harness (Phase 2)**
- DB-backed tests need `docker compose up -d postgres`. `tests/conftest.py` recreates a `quantis_test` database per run (`Base.metadata.create_all`) and gives each test a `NullPool` engine plus an outer transaction rolled back at teardown (`join_transaction_mode="create_savepoint"`), so service code may `commit()`. Fixtures: `db_session`, `app`, `client` (httpx ASGI, DB dependency overridden).
- `conftest.py` exports `ENV`/`DATABASE_URL`/`JWT_SECRET_KEY` at import time because `app.main` builds `app = create_app()` on import. `tests/utils.py::build_app` imports `create_app` lazily for the same reason.
- Pure unit tests (`tests/unit`) must not use `db_session`, so they run without Docker. Migration tests (`test_migrations.py`) are synchronous on purpose (async `env.py` uses `asyncio.run`).
- `get_settings()` and `get_engine()`/`get_sessionmaker()` are `lru_cache`d; tests that change env must call `cache_clear()`.
- `AppError(error_code, detail, status_code=401, headers=None)` in `core/exceptions.py` is the way to raise `ErrorResponse` errors; `create_app()` renders it. `RequestValidationError` is rendered the same way (`VALIDATION_ERROR`).
- `CORS_ORIGINS` is a JSON array in the environment (pydantic-settings decodes lists as JSON).
- Never run two pytest processes that use `db_session` at once: each run drops and recreates the shared `quantis_test` database, so a partial run started during a full run breaks it with spurious failures and errors. The full suite takes ~8 minutes.
- Alembic's `compare_metadata` ignores CHECK constraints; `test_migration_check_constraints_match_the_models` covers them by comparing a migrated DB with a `create_all` DB. Keep migrations' CHECK text in sync with `sql_in(...)` in the models.

**Under-specified items to resolve before or during the relevant task**
- *Rate limiter* (T024) is settled: in-memory per-instance sliding window, IP hash `sha256(f"{ip}:{JWT_SECRET_KEY}")` (`research.md:66`, `plan.md:41`); up to 2× burst under `max-instances=2` is accepted. The client IP is read `TRUSTED_PROXY_HOPS` entries from the right of `X-Forwarded-For` (polish P1; it was the spoofable first hop). The key map is still unbounded against rotating IPs (known debt in `plan.md`, Complexity Tracking). The limiter lives on `app.state.demo_rate_limiter`, created per `create_app()`.
- *Password complexity* is in `openapi.yaml` as a `pattern` (`^(?=.*[A-Za-z])(?=.*\d).{8,128}$`) and mirrored in `UserRegisterRequest` (which needs `regex_engine="python-re"` because of the lookaheads) and in `frontend/src/validation/auth.ts`.
- *`VALIDATION_ERROR`* is now emitted by the `RequestValidationError` handler in `create_app()` (pre-flight commit A). T048 parity must also make FastAPI's generated `/openapi.json` drop its raw `HTTPValidationError` 422 entries.
- *Logout of an already-revoked token* was unspecified; the builder chose `200` (idempotent, first `revoked_at` kept). Confirm with `agy` and, if agreed, add it to the `/logout` description in `specs/openapi.yaml` (both copies).
- *Missing from tasks*: CI workflow (`.github/workflows/` is in the constitution's layout) and `sample_data/` are not covered by any 001 task.

**Open follow-ups** (each belongs to the task that creates the thing it touches)
- *pt-BR interface, for `agy`*: the Constitution's English mandate covers code, tests, commits and comments; the Portuguese UI copy in `frontend/src/i18n/ptBR.ts` is product content and needs ratifying (terminology: achado, anomalia, exposição financeira, valor atípico, Lei de Benford, lote, sinalizado). The `description` / Open Graph tags stay English (crawlers read static HTML).
- *Feature 005* (builder's choices; `agy`'s verdict of 2026-12-07 ratified the paths, the empty `<v>` keyed on `t="str"` (now in `specs/domain.md`), command words read outside string literals while `|`, `[`, URIs, UNC paths and function names stay raw, the new identifier tokens also making inferred keys, and the physical row cap failing in the worker). Still noted, not ruled on one by one:
  - **Sweep scope.** The local sweep deletes only the app's own keys and `*.part` files; batch recovery also clears `storage_key`; files of deleted demo users are left to the local sweep / GCS lifecycle rule.
  - **Frontend URL check.** `downloadAuditExport` accepts only `https:` / `http:` `download_url`s (no `javascript:`), and a non-empty filename.
  - **Lint exemptions.** `report_worker_slot(timeout=...)` carries `# noqa: ASYNC109` (an `asyncio.timeout` around the caller would cancel the work, not just the wait); the `iterparse` call carries `# noqa: S314` (openpyxl parses the same part with the same stdlib parser; expat >= 2.4 caps entity expansion; no external entities).
  - **Migration gate.** Merges fail the gate with a request to extend it. `ADD COLUMN ... NOT NULL` without a default is not on the ruled list and is not flagged.
  - **Rollout done (2026-12-07):** the hourly Cloud Scheduler job `quantis-maintenance-sweep` exists and its manual run answered 200 (see §6).
- *Post-004 maintenance, for `agy`* (2026-12-06):
  - **Worst case vs. the browser timeout** — resolved by Feature 005 T012–T014: a sync batch waits at most `SYNC_BATCH_SLOT_TIMEOUT_SECONDS` (15 s) for a report slot, then gets 429 with no row written, and the panel submits with `sync=false` by default.
  - **Production cutover — done (2026-12-07).** `cd.yml` keeps setting only `ENV` (no model names in the workflow). The `VERTEX_MODEL_NAME` override is gone from `quantis-api`, and a live Q3 report was written by `gemini-4-hydrogen` after PR #4 (see §6). The 2027-01-28 deadline is met. A live batch has not been run yet.
  - **Running `gcloud` here:** the host's default `gcloud` project is another of the user's projects; pass `--project=quantis-cloud-jvf` on every command.
  - **Stale names outside the specs:** both features' `tasks.md` still name `gemini-2.5-flash` (ticked tasks; left as written, by the user's decision). The 004 plan / research / quickstart and `GEMINI.md` were synced by `agy` with the Node 24 action majors and the `workflow_run` trigger.
  - **No `paths-ignore` in `ci.yml`** (user's decision, 2026-12-06): CI runs on every push and pull request, so required checks never hang as pending and CD (`workflow_run` on CI success) is never blocked by a skipped run. The CD trigger is now `workflow_run` (closer to spec Clarification "after all pre-merge quality checks pass").
  - Gemini 4 ignores `temperature`, `top_p` and `top_k` (fixed at 1.0 / 0.95 / 64); the specs still send `temperature=0.0` for older models, and the code does too.
- *Feature 004 (Phases 4 & 5 Gate Verdict & Rulings by `agy`, 2026-11-14)*:
  - **Gate Verdict**: **APPROVED (0 blockers)** across `T014`–`T026` (`0626906`..`e4c9cbb`, including `13c13c9` and `9e84052`).
  - **Ruling 1 — Port Feature 003 Numeric Consistency Guard to Batch Prose (`T026a` / `T026b`, REQUIRED before/with Phase 6)**:
    - Under `FR-010` (*"mismatched numbers can never be persisted or returned to the user"*), `reconcile_batch_synthesis` in `backend/app/services/batch_anomaly_service.py` MUST validate every quantitative figure in `LLMBatchEvaluationSynthesis.summary_narrative` and each matched candidate's `LLMTransactionEnrichment.explanation` by reusing `_prose_figures`, `_is_audit_figure`, `_numerals`, `_SOURCE_NUMERAL_PATTERN`, and `EXEMPT_PROSE_FIGURES` from `backend/app/services/executive_report_service.py`.
    - **Batch Ground-Truth Allow-List (`batch_ground_truth_figures`)**:
      1. *Batch totals & scores*: `total_transactions`, `total_monetary_volume`, `total_anomalous_exposure`, `anomaly_count`, `candidates_shown` (`min(anomaly_count, PROMPT_CANDIDATES_LIMIT)`), `baseline.batch_risk_score`, and the reconciled `batch_risk_score`.
      2. *Severity & category counts and shares*: for each of the 4 severities (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`) and 5 categories, its count across `baseline.anomalies`, its `%` share of `anomaly_count` (`count * 100.0 / anomaly_count` when `anomaly_count > 0`), its `%` share of `total_transactions` (`count * 100.0 / total_transactions`), and `total_anomalous_exposure * 100.0 / total_monetary_volume` (when `total_monetary_volume > 0`).
      3. *Statistical & rule parameters*: batch distribution stats on `abs(amount)` (`median`, `mad`, `mean`, `std`, `q1`, `q3`, `iqr`, upper Tukey `fence = q3 + 1.5 * iqr`), plus rule constants (`3.5`, `7.0`, `3.0`, `6.0`, `1.5`, `2.0`, `1000`, `10000`, `5000`, `25000`, `85`, `99.9`, `4250`, `4995`, `8500`, `9990`, `21250`, `24975`, `24`).
      4. *Transaction & candidate figures*: for every submitted transaction, `row_index` and `abs(amount)`; for every `CandidateAnomaly` in `baseline.anomalies`, `confidence_score`, `confidence_score * 100.0`, the enriched `confidence_score` and `confidence_score * 100.0` (when enriched), and all numerals extracted via `_SOURCE_NUMERAL_PATTERN` from the deterministic `candidate.explanation` and `candidate.audit_flags` (which cover `DUPLICATE_OF_ROW_<n>`, split window sums, and z-scores).
      5. *Identifier token exemptions*: whole `_SOURCE_NUMERAL_PATTERN` tokens (and `abs` values) from non-formula `batch_name`, and from each submitted transaction's non-formula `transaction_id`, `counterparty`, and `timestamp` (`transaction_timestamp`).
    - **Enforcement**: If any figure extracted by `_prose_figures(text)` from `synthesis.summary_narrative` or any matched candidate's `enrichment.explanation` is neither in `EXEMPT_PROSE_FIGURES` / identifier token exemptions nor matched by `_is_audit_figure(figure, exact_figures, rounded_figures)`, `reconcile_batch_synthesis` MUST raise `AdvisorUnavailableError(f"LLM batch prose contains unverified quantitative figure: {figure.literal!r}")`, causing `evaluate_batch` to catch it and return `DETERMINISTIC_FALLBACK` (`is_fallback=True`, `model_name="deterministic-fallback-v1"`).
  - **Ruling 2 — Ratified Builder & Review Decisions (`research.md` & `tasks.md` updated)**:
    - *Upper-tail outliers (`9e84052`)*: Ratified and synced in `research.md` §3 and `tasks.md` `T019` (`M_i > 3.5` when `MAD > 0`, `Z_i > 3.0` when `MAD == 0` and `sigma > 0`, or `x_i > Q_3 + 1.5 * IQR` when `n >= 4` and `IQR > 0`).
    - *Model batch score floor (`9e84052`)*: Ratified (`max(baseline.batch_risk_score, clamp_batch_risk_score(synthesis.batch_risk_score))`); individual `confidence_score` remains clamped to `[0.0, 1.0]` without a floor.
    - *Confidence constants, prompt cap & brevity bounds (`9e84052`)*: Ratified (`0.95` formula/duplicate, `0.85` 2x-threshold outlier, `0.78` splitting, `0.75` standard outlier, `0.70` round spike/keyword, `0.60` IQR-fence-only outlier; `PROMPT_CANDIDATES_LIMIT = 15`; prompt task bounds of 1–5 flags, `<= 300` char explanation, `<= 600` char narrative; `batch_name.removeprefix("'")` before `is_formula_injection`).
    - *Clean batches*: Ratified that batches with `0` deterministic findings skip Vertex AI and return `evaluation_mode="DETERMINISTIC_FALLBACK"`, `is_fallback=True`, `batch_risk_score=0.0`, `risk_tier="LOW"`.
    - *Formula & duplicate rules*: Ratified that `SUSPICIOUS_DESCRIPTION_OR_INJECTION` inspects `description` and `counterparty` while neutralizing `transaction_id`, `counterparty`, `timestamp`, and `batch_name` on persistence; duplicate key uses `round(abs(amount), 2)` and ISO date (or first 10 chars).
    - *Phase 4 worker & storage*: Ratified `T014`–`T017` (`{batch_id}.batch.json`, shared Cloud Tasks queue/SA/audience, `process_batch_evaluation(..., raise_on_claim_error=True)` returning `500` on DB claim errors for Cloud Tasks retry and `200` idempotently on missing/already-claimed batches, and `202` with `FAILED` status when Cloud Tasks dispatch fails).
  - **Ruling 3 — Live Vertex AI 15-Candidate Smoke Test Requirement**:
    - Offline/CI Phase 6 tasks (`T027`–`T030`) require no live GCP credentials (`VERTEX_AI_ENABLED=false`, mocked Vertex AI fixtures per `spec.md` Assumptions).
    - **Pre-Production Release Gate**: Before flipping `VERTEX_AI_ENABLED=true` on the production Cloud Run `quantis-api` service, execute a one-time live Vertex AI smoke test against `gemini-2.5-flash` (`us-central1`) using both preloaded demo sample batches (`Q4_2026_Wire_Disbursements_Batch`, `FY2026_Corporate_Card_Settlements`) and a 15-candidate batch to verify `finish_reason == STOP` (no `MAX_TOKENS` truncation under `4096`), single-attempt latency (`< 15s` per `SC-004`), and the `T026b` numeral-guard pass/fallback rate.
- *Feature 004 (Phase 6 & Post-Phase 5 Hardening Gate Verdict & `T026c` Rulings by `agy`, 2026-11-14)*:
  - **Gate Verdict**: **APPROVED (0 blockers)** across `T026a`–`T026b` and `T027`–`T030` (`345c004`..`defc44b`), with **`T026c` REQUIRED before running the Ruling 3 live `gemini-2.5-flash` smoke test**.
  - **Ruling 1a — `T026c` Pre-Smoke-Test Numeral Guard Refinements (`backend/app/services/batch_anomaly_service.py` & `backend/tests/unit/test_batch_anomaly_service.py`)**:
    1. *Extend guard to surviving model `audit_flags` (`FR-010`, resolves R1)*: In `reconcile_batch_synthesis`, pass every surviving model-contributed audit flag on each reconciled candidate (`reconciled_candidate.audit_flags[len(candidate.audit_flags):]`) into `_validate_batch_prose_numerals` alongside `synthesis.summary_narrative` and used `enrichment.explanation` strings. Any unverified figure in a kept model flag raises `AdvisorUnavailableError` and triggers `DETERMINISTIC_FALLBACK`. Flags dropped by `_bounded_flags` (`> 10` total) or on unflagged/duplicate rows are not returned and not checked.
    2. *Exclude model-generated `batch_risk_score` and enriched `confidence_score` from self-validating prose (resolves R2)*: Remove `reconciled.batch_risk_score` and enriched `candidate.confidence_score` / `candidate.confidence_score * 100.0` from `batch_ground_truth_figures`. Only deterministic Stage A scores (`baseline.batch_risk_score` and each baseline candidate's deterministic `confidence_score` and `confidence_score * 100.0`) belong in the allow-list, preventing the LLM from self-authorizing an arbitrary prose figure by emitting a matching score/confidence.
    3. *Exclude raw `1..N` unflagged row indices, amounts & identifiers (resolves R4)*: Remove `range(1, len(transactions) + 1)` and all-row `amounts` from `batch_ground_truth_figures`. Include `candidate.row_index` and `abs(candidate.amount)` strictly for the flagged candidates in `baseline.anomalies`, while adding batch `min(amounts)` and `max(amounts)` (`minimum` and `maximum`) to `_AmountStatistics.figures()`. Likewise, restrict `batch_identifier_figures` to non-formula `batch_name` and the flagged candidates in `baseline.anomalies` (non-formula `transaction_id`, `counterparty`, and `transaction_timestamp`, i.e., fields not in `candidate.formula_fields`), never unflagged rows omitted from the prompt.
    4. *Use post-reconciliation severity & category counts in `batch_ground_truth_figures` (resolves R7)*: Compute severity counts (`by_severity`) and category counts (both primary `anomaly_category` and all-matched `candidate.categories`), plus their `%` shares of `anomaly_count` and `total_transactions`, over `active_anomalies = reconciled.anomalies if reconciled is not None else baseline.anomalies` instead of stale `baseline.anomalies`, so narratives citing post-reconciliation counts match the persisted findings table.
    5. *Add derived batch anomaly rate (`anomaly_count / total_transactions` %) & grounded shares (resolves R8)*: Add to `batch_ground_truth_figures`: (a) overall batch anomaly rate `baseline.anomaly_count * 100.0 / baseline.total_transactions` and its clean complement `(baseline.total_transactions - baseline.anomaly_count) * 100.0 / baseline.total_transactions` (when `total_transactions > 0`) so `"5 of 60 transactions (8.3%)"` passes on live `gemini-2.5-flash` output; (b) each flagged candidate's `%` share of `total_monetary_volume` (`abs(candidate.amount) * 100.0 / total_monetary_volume`), `%` share of `total_anomalous_exposure` (`abs(candidate.amount) * 100.0 / total_anomalous_exposure`), and multiple of the batch median (`abs(candidate.amount) / statistics.median` when `median > 0`); and (c) risk tier floor thresholds (`20.0`, `50.0`, `75.0` from `RISK_TIER_FLOORS`) in `RULE_FIGURES`.
    6. *Accepted / No-Change Items (R3, R5, R6, R9)*: Inherited `EXEMPT_PROSE_FIGURES`, suffix-rounded rule constants, standard US/UK number formatting in `_prose_figures`, and prompt truncation metadata require no changes for Feature 004.
    7. *Documentation Drift Reconciled*: `GEMINI.md` updated to `18` OpenAPI operations (`17` `ErrorCode` values); `quickstart.md`, `spec.md`, `plan.md`, and `research.md` updated to branch `feature/004-ci-cd-cloud-deployment-vertex-ai`, Node.js `22+` (`>= 22.12`), and `7` component schemas.
- *Feature 004 (T026c Final Sign-Off Verdict by `agy`, 2026-11-14)*:
  - **Gate Verdict**: **`T026c` (`101d2ce..34551a1`) APPROVED AS-IS (0 blockers, 33 / 33 Feature 004 tasks complete & signed off)**. All local and CI tasks for Feature 004 are officially closed.
  - **Disposition of the 4 Builder Edge-Case Notes**:
    1. *Glued `SNAKE_CASE` tokens (`OVER_250000_LIMIT`) vs. spaced figures (`"AMOUNT 250000 OVER LIMIT"`)*: **Ratified as-is.** `_prose_figures` intentionally matches free-standing prose figures so `UPPER_SNAKE_CASE` audit flags and identifier tokens (`MODIFIED_Z_SCORE_EXCEEDED`, `DUPLICATE_OF_ROW_13`, `JUST_BELOW_5000_APPROVAL_LIMIT`) are treated as categorical labels, while prose-like model flags containing spaced numerals are strictly validated against `batch_ground_truth_figures`.
    2. *Model's upgraded `batch_risk_score` in `summary_narrative` (and overlap with rule confidences like `95`)*: **Ratified as-is.** Excluding `reconciled.batch_risk_score` and enriched `confidence_score` closes the self-authorization loophole (R2) while keeping the deterministic baseline score and risk tier floors (`20`, `50`, `75`) in the allow-list. Whether `gemini-2.5-flash` repeats its own upgraded `batch_risk_score` in `summary_narrative` will be measured empirically during the Ruling 3 live smoke test.
    3. *Clean percentage (`91.7%`) vs. explicit clean count (`total_transactions - anomaly_count`, e.g., `"55 of 60"`)*: **Approved as-is without a pre-smoke-test code round-trip.** Both deterministic narratives and the prompt's `"batch"` summary frame counts around `anomaly_count` and `total_transactions` (`"5 of 60 transactions"`). If the Ruling 3 live `gemini-2.5-flash` smoke test (`backend/scripts/vertex_smoke_test.py`) observes false-positive fallbacks on explicit clean counts (`total - anomaly_count`) or self-quoted `batch_risk_score`, `total - anomaly_count` can be added in a 1-line post-smoke-test tune alongside any empirical prompt adjustments.
    4. *Stale baseline severity counts after model severity upgrade*: **Ratified as-is (by design).** Once Stage C reconciles an upgraded severity on a finding, the persisted `FlaggedTransactionAnomalyResponse` table reflects the post-reconciliation severity distribution; `summary_narrative` must agree with the persisted findings table (`FR-010`) rather than quoting stale pre-upgrade counts.
- *Feature 004 (T026c), for `agy`* (builder's notes; ratified above):
  - **The flag check reads spaced figures only.** Model flags are usually `SNAKE_CASE`, and the feature 003 reader never reads a number glued to a letter, `_` or `-`: `OVER_250000_LIMIT`, `EXPOSURE_92.9_PCT` and `Z_SCORE_2302.88` give no figure, so they are returned unchecked. `"AMOUNT 250000 OVER LIMIT"` is read and refused. R1 is closed for prose-like flags only.
  - **The model's own score in its narrative now falls back.** After item 2, "the review raises the score to 96.5" (or "to 88") is refused, because the number is only the model's. The prompt asks for a `batch_risk_score`, so this phrasing is likely; the smoke test will show how often. It still passes when the number happens to be a batch figure: "to 95" is kept whenever a formula or duplicate finding exists, since their rule confidence 0.95 is allowed as 95 (likewise 85, 78, 75, 70 and 60).
  - **The clean count is not a figure.** Item 5a adds the clean percentage, not `total_transactions - anomaly_count`: "55 of 60 transactions were clean" is refused (55), while "91.7% were clean" passes.
  - **More derived figures, more accidental matches.** A whole-number percentage passes when it is within 0.5 of any figure: in the 13-row test batch "92%" now matches the 92.31% clean complement, so the test's unverified confidence became 88%.
  - **Identifier tokens** come from every flagged candidate, also those beyond the 15 the prompt shows, and from the stored field (cut to its column length, not to the prompt's 64 characters).
  - **Stale counts are refused.** After the model raises a severity, the rules' own count ("4 of the 6 findings (66.7%) are HIGH") is refused, although the prompt showed exactly that. The model must count its own output.
- *Feature 004 (Phase 5), for `agy`* (historical notes from the build, resolved/ratified above):
  - **Numbers in the model's prose are not checked** (review Important 4; resolved by T026a/T026b under Ruling 1). The narrative and the per-finding explanations are free model text: they could state an amount, count or exposure different from the computed ones. FR-010 says mismatched numbers must never be returned; feature 003 solved the same problem with `_validate_prose_numerals`.
  - **Upper-tail outliers.** research.md §3 writes `|M_i| > 3.5` but says amounts that *exceed*; the builder flags the upper tail only (review fix), so a $150 fee among $3,000 payments is not a HIGH outlier.
  - **Model score floor.** The model's batch score is floored at the deterministic score (it can raise the tier, never lower it). Confidence is not floored.
  - **Builder-chosen numbers** (the spec gives none): outlier MEDIUM 0.75 / LOW 0.6, "extreme" at twice the cut-off; keyword MEDIUM 0.7; round spike MEDIUM 0.7; 15 prompt candidates; the brevity limits in the prompt's task text (1–5 flags, 300 / 600 characters).
  - **Clean batches are `DETERMINISTIC_FALLBACK`.** The model is never asked about a batch without findings, so it is stored as a fallback even with Vertex AI on. The UI says the AI advisor was not used.
  - **Formula detection** covers description and counterparty only (research §3). A formula transaction_id or timestamp is neutralized for storage but not flagged. `"- Refund"` or `"@ John"` descriptions are CRITICAL (the feature 002 rule). A payment and its refund (+500/−500) are duplicates (the spec's `abs` key).
  - **Non-ISO timestamps** use their first ten characters for the duplicate date (so `"Nov 6, 2026"`-style dates of 2026 and 2027 collide) and are left out of the splitting rule without a flag.
  - **Stranded batches** — resolved by Feature 005 (the maintenance sweep marks them FAILED after `STALE_BATCH_EVALUATION_TIMEOUT_MINUTES`).
  - **Client timeout** — resolved by Feature 005 T012–T014 (bounded slot wait, `sync=false` by default).
  - **SC-004 vs research §3**: SC-004 says fallback within 15 s; 3 attempts of 15 s plus backoff is about 46.5 s (inherited from feature 003).
  - **Untested**: the worker's cancellation path; no live Vertex AI call (measure the fallback rate and `finish_reason` on a 15-candidate batch before enabling `VERTEX_AI_ENABLED`).
- *Feature 004 (Phase 4), for `agy`* (review at the phase gate; the T017 placeholder and the T022/T023 constraints below were met in Phase 5):
  - **Placeholder worker (resolved by T022).** T017 must call `batch_anomaly_service.process_batch_evaluation`, but tasks.md creates that module in T022 (Phase 5). With the user's approval, T017 added `backend/app/services/batch_anomaly_service.py` holding only `async def process_batch_evaluation(batch_id: uuid.UUID, *, raise_on_claim_error: bool = False) -> None`.
    - It evaluates nothing. It logs one WARNING per call with `extra` fields `event="batch_evaluation_placeholder_noop"`, `batch_id`, `raise_on_claim_error`, `placeholder_task="T017"` and `implemented_by_task="T022"`.
    - So the worker route answers 200 for every verified delivery, and `LocalTaskDispatcher.dispatch_batch_evaluation` schedules a no-op. Nothing can create a batch before `POST /api/v1/batches` (T023), so no batch is left unprocessed.
    - The default is `False`, as T022's task text says. The user's Phase 4 note wrote `= True` and also asked for T022's exact signature; the two disagree, and the builder followed tasks.md. The route passes `raise_on_claim_error=True` explicitly either way.
    - T022 must replace the body and remove the placeholder log. No test pins the log.
  - **For T022/T023 (from the Phase 4 review):**
    - The placeholder acknowledges deliveries (200) without running anything. T022 must land before T023 makes batches creatable, or `sync=false` batches would stay PENDING.
    - `task_dispatcher` and `endpoints/tasks.py` import `batch_anomaly_service` at module level. T022 must import the Vertex SDK lazily, and must not import `task_dispatcher` from the service (a cycle); dispatch belongs in the endpoint, as in `audits.py`.
    - T022 must keep "unknown batch id answers 200"; the contract test only passes today because the placeholder ignores its input.
    - `RecordingDispatcher` and `FailingDispatcher` in `test_reporting_and_export_endpoints.py` implement only `dispatch_audit_job`, so they no longer satisfy `TaskDispatcher`. They still work through `dependency_overrides`. T023's tests use their own dispatchers (`RecordingBatchDispatcher`, `FailingBatchDispatcher`) that implement both methods.
  - **CI permission scope.** `pull-requests: read` is workflow-wide, as `agy`'s warning specified. Only `secret-scan` needs it; job-level permissions would be tighter.
  - **Shared queue.** Batch tasks go to the same `CLOUD_TASKS_QUEUE_PATH`, service account and audience as audit tasks; the spec defines no separate queue.
  - **Batch task request** — the real `CreateTaskRequest` is now built (Feature 005 T017).
- *Feature 004 (Phase 3), for `agy`* (`agy` approved Phase 3 on 2026-11-12; these stay open as deployment notes):
  - **Migration before the smoke test.** `cd.yml` follows research.md §1.2's order: migrate, deploy the candidate, smoke check, shift traffic. So the schema changes while the previous revision still serves all traffic, and a failed smoke check leaves the database migrated with the old code live. Nothing downgrades it. Every migration must therefore be backward compatible with the revision before it (expand, then contract in a later release). Enforced since Feature 005 by `tests/unit/test_migration_safety.py` (T018).
  - **Smoke-check flags.** research.md says `curl --fail --retry 5 --retry-delay 3`. The user's kickoff ruled `--fail --silent --show-error --retry 3 --retry-delay 5 --retry-all-errors`; the builder added `--max-time 30`. With `--retry-all-errors` a 5xx is retried three times before the step fails.
  - **Migration secret.** `quantis-migration-database-url` is the builder's name. `quantis-deployer` needs `roles/secretmanager.secretAccessor` on it, which plan.md's IAM list does not grant. The URL must be `postgresql+asyncpg://` on Neon's direct host.
  - **Not provisioned by `cd.yml`:**
    - Both Cloud Run services must already exist, because `--no-traffic` is refused when a deploy creates a service.
    - The API's runtime configuration (`DATABASE_URL`, `JWT_SECRET_KEY`, `CORS_ORIGINS`, the GCS and Cloud Tasks settings) is inherited from the previous revision. Only `ENV=production` is set by the workflow.
    - Repository variables `GCP_PROJECT_ID`, `GCP_PROJECT_NUMBER` and `API_BASE_URL`.
    - Public (unauthenticated) access to both services; the smoke checks send no identity token.
  - **CD did not wait for CI** (resolved on the branch by `4e96a6b`, once merged). On 2026-11-16 `c2af064` failed CI while CD migrated production and deployed an API candidate; the web deploy then failed on `iam.serviceaccounts.actAs` for the default compute service account.
  - **Node 22** in `ci.yml`, where research.md says 20: `frontend/package.json` requires `>= 22.12`.
  - **Unverified:** no run on GitHub yet. In particular the suite has never run on Linux (the POSIX-only test, and `google.cloud.tasks_v2`, which cannot be imported on this host), and the `127.0.0.1:5432:5432` service port form and `astral-sh/setup-uv@v6` inputs were written from memory.
  - **Coverage floor** 93% (`fail_under`, polish P6).
- *Feature 004 (Phases 1–2), for `agy`* (builder's choices where the spec was silent or could not be followed literally):
  - **CHECK and FK names.** PostgreSQL identifiers are capped at 63 bytes, and `ck_transaction_batch_evaluations_` already uses 33. The volume and exposure checks are named `monetary_volume_non_negative` and `exposure_non_negative` (data-model.md names neither). The anomaly FK is named `fk_flagged_tx_anomalies_batch_evaluation_id`, because the `fk_` convention would give 82 characters.
  - **`default: null`.** `specs/openapi.yaml` documents `TransactionItemInput.category` and `description` without a default, while Pydantic emits `default: null` for `Field(default=None)`. The schema drops it with `json_schema_extra`, so the generated schema matches the spec.
  - **Relationship added in T005.** T005's column list has no relationship, but T022 requires `selectinload(TransactionBatchEvaluation.anomalies)`.
  - **Not enforced in the database:** `audit_flags` 1–10 items and `explanation` 10–1500 characters (data-model.md lists them; no CHECK is specified, and the public response schema declares no bounds).
  - **Image size.** `google-cloud-aiplatform` and its dependencies are now in the production image (`uv sync --frozen --no-dev`), though the plan's adapter can run on `google-genai` alone.
  - **plan.md** says "6 new OpenAPI component schemas" and then lists 7; there are 7.
- *Feature 003, `agy`'s post-Phase 3 rulings (2026-11-06)*: implemented in `T017a`/`T017b` (`f40e218`, `4012e45`, review fix `f1616ef`).
  - Ruling 1 (`_validate_prose_numerals` / `ground_truth_figures`) follows the ruled allow-list and exemptions, with these deviations:
    - The prose pattern is `(?<![A-Za-z0-9_.,-])-?\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z0-9_-]|[.,]\d)`. The ruled `(?![A-Za-z0-9_.-])` skipped sentence-final figures ("... 99.") or cut "143,000.00." to `143`.
    - A comma is a boundary, and a leading `-` belongs to the figure. Without that, `-48,000` was read as the exempt `000`, and `-5,291.86` as `291.86`.
    - Figures are compared unsigned, and the allow-list holds `abs()` values too.
  - Rulings 2 / 3a / 3b / 3c and the other ratifications are as written: `report_worker_slot()` (2 per loop) and `MAX_OUTPUT_TOKENS = 4096`.
- *Feature 003 (Phase 6), for `agy`* (FR-008, found while verifying; not changed):
  - The frontend's default `API_BASE_URL` is `http://localhost:8000` (`frontend/src/types/auth.ts`, pinned by `tests/types.test.ts`). FR-008 names test harnesses, `.env.example` service endpoints and host bindings, so the builder read this default as outside it. Edge reached the API through it without a visible delay.
  - `CORS_ORIGINS` defaults to `http://localhost:5173` (`config.py`, `.env.example`). It is the browser's origin, not an address the backend connects to, and it must match the URL Vite prints.
- *Feature 003 (Phase 5), for `agy`* (from the build and the Phase 5 review):
  - **Ratified by agy's Phase 5 verdict (2026-11-09, `a4ca08f`):** the T031b written-precision rule; a dispatch failure answering 202 with the job FAILED; a worker claim failure answering 500 so the queue retries; cloud settings validated per request; the plain-dict Cloud Tasks request.
  - **Real Cloud Tasks request** — resolved by Feature 005 T017 (`test_real_create_task_request_protobuf_for_audit_and_batch`).
  - **Certificate fetches:** Google's certificates are fetched on every task delivery. The `Request` is shared, but there is no certificate cache.
  - **Not set:** the Cloud Tasks dispatch deadline and task names (deduplication). Infrastructure must keep the queue's dispatch deadline and Cloud Run's request timeout above the worker-slot wait plus a 100k-row audit.
  - **Known numeral-guard false positives (all fall back safely):**
    - `fiscal 2025-2026` (2025 is checked);
    - `Tier 1B` (read as 1 billion);
    - `15m` minutes (suffixes are case-insensitive);
    - `45 thousand`, `1.2 million`;
    - `30.103%`;
    - `45/180 days`.
    - Glued forms such as `777x` are still never read.
  - **Dotted name tokens:** a name like `Q3.2026` gives the single token `3.2026`, so 2026 is not exempt there.
- *Feature 003 (Phase 4), for `agy`* (from the build and the Phase 4 review):
  - **Resolved by agy's Phase 4 verdict (2026-11-09):** the numeral-guard false positives and loopholes listed here became T031a/T031b (implemented, see Phase 5). SC-003 is now < 30 s on a 1 GiB Cloud Run instance (measured 26.3 s XLSX / 13.1 s CSV for 100k x 25; peak ~384 MiB plus ~100 MiB of openpyxl `/tmp` spooling).
  - **Still open:** the numeral guard has never seen real model output. Before enabling `VERTEX_AI_ENABLED`, measure the fallback rate on both samples.
  - **Production 307** — resolved by Feature 005 T008–T011: a signed export is a JSON `200` the browser downloads directly.
  - **Export decisions made by the builder:**
    - **A completed job whose source file is gone still exports.** Sheet 2 holds the headers and a notice; the dashboard and the log are complete. No spec response covers this. It is common today: jobs completed before T008, and the never-swept tmpfs.
    - **A newly written executive report clears `export_storage_key`**, because the dashboard quotes the report. A build that raced a regeneration is not cached.
    - **Plain CSV decimals become numbers.** Integers with at most 11 digits, no leading zeros. Grouped and currency text stays text.
    - **A benign XLSX formula without a cached value** is written as `'`-prefixed text, so the export never contains a live formula.
    - **Non-ASCII filenames** collapse to an ASCII stem (`relatório` → `relatorio`); there is no RFC 5987 `filename*`.
    - **`storage_service.export_key` and the key pattern were added in T021.** They overlap T029.
  - **Exports pile up beside the uploads** — resolved by Feature 005 (local sweep after `LOCAL_STORAGE_RETENTION_HOURS`; GCS lifecycle rule).
  - **The user's request named the route `/api/v1/audits/{audit_id}/export/excel`.** The canonical spec's `/api/v1/audits/{job_id}/export` was built.
- *Feature 003 (Phases 1–2), for `agy`*:
  - Completed uploads are kept for the export (T008); since Feature 005 the local sweep deletes them after `LOCAL_STORAGE_RETENTION_HOURS`.
  - data-model.md lists `export_storage_key` pattern `^[0-9a-f-]{36}\.export\.xlsx$` as a constraint, but neither tasks.md nor the migration spec adds a CHECK, so none exists.
- *Feature 002 (from the Phase 2 review)*:
  - Staging/production: `GCSStorageProvider` raises `NotImplementedError`, so a valid upload there is an unstructured 500 (and the worker marks such a job FAILED with the internal-error message). This is the boundary `agy` ratified. Per the post-Phase 3 sync, the cloud storage milestone will map it to 503, which `openapi.yaml` does not list yet.
- *Feature 002, Phase 4 open items*. `agy`'s rulings (T029a/T029b) resolved C1 (column caps), I1 (concurrency 1), I4 (temporal key exclusion), M1 (Benford ID/sequence suppression), M2 (benign XLSX formulas), M3 (FR-009 now says "by type and severity") and M5 (delimiter sniffing). Still open:
  - **Stranded jobs / upload sweep (I5)** — resolved by Feature 005 (maintenance sweep: recovery after `STALE_AUDIT_JOB_TIMEOUT_MINUTES`, age-based local sweep). Still open: `LocalStorageProvider` does not check ownership or permissions of an existing `LOCAL_UPLOAD_DIR`.
  - *For `agy`* (raised with T029b; implemented as ruled):
    - Benford suppression by header token also drops common amount headers: `invoice_amount` (`invoice`), `amount_due` (`due`), `account_balance` (`account`), `posted_amount` (`posted`). These are typical Benford targets.
    - The ruling lists `[` as an external reference, so structured table references (`=SUM(Table1[Amount])`, `=[@Qty]*[@Price]`) are flagged CRITICAL. `!` is matched only as part of DDE (`|`); plain `=Sheet2!B4` is benign (builder's reading of research §3, "`!` preceded by a program/topic").
    - A benign XLSX formula without a cached value (any openpyxl-written workbook) is profiled as text, so a numeric column with one such cell becomes CATEGORICAL.
    - XLSX headers keep the text rule: a header starting with `=` is still a CRITICAL column-level finding.
    - Excel error literals (`#DIV/0!`, `#VALUE!`) are not NA tokens, so they make a column CATEGORICAL.
    - Semicolon CSVs with decimal commas (`1,5`) split correctly but the values are not parsed as numbers.
  - The four post-T029b items (empty `<v>`, near-arithmetic sequences and ID tokens, command-word precision and IMAGE/REGISTER, physical row cap) — resolved by Feature 005 T015/T016.
  - *Minor (review)*: a `DataTableFormula` without a cached value becomes `str(obj)`, whose repr holds a memory address. `audit_spreadsheet`'s `max_columns` defaults to 100 instead of being keyword-required like `max_rows`.
  - *Minor*:
    - `row_index` counts non-blank data rows, so it drifts from the sheet's row number when there are blank rows (M4).
- *Feature 002, Phase 5 open items* (from the Phase 5 review; none blocks Phase 6):
  - `ensure_demo_sample_audits` commits the caller's request session (safe today: GETs have no pending writes). Seeding in its own `get_sessionmaker()` session would also need a `demo_seed` patch in `conftest.db_session`.
  - The sample check runs on every demo read, including each 1.5 s poll (one PK count). A process-level "seeded" flag was declined: the test harness rolls the samples back between tests while such a flag would stay set.
  - Only the selected job is polled. A job that is uploaded and then left for another one shows its old status until it is selected again.
  - Each eligible Benford chart adds 9 tab stops (one per digit bar); the `<details>` table holds the same data.
  - Uploaded anomalies get `uuid4` ids, so if two findings ever shared (severity, row, column, type) the report's id tie-break would differ from the engine's order. No current detector produces such a pair.
  - Untested: switching jobs mid-poll, a stale report response after a fast filter change, and two concurrent seeders on separate connections (the savepoint harness cannot do this; the 001 refresh-race tests show how).
  - Seeded samples are replaced when `SAMPLE_SEED_VERSION` is bumped (polish P9; a pinned fingerprint test says when).
  - Engine thresholds carry float noise into `expected_or_threshold`, for example `Within [-5291.86125, 10595.228749999998]`.
  - SC-003 (poll < 200 ms p95) was measured once (11 ms) on an idle server. It was not measured while a 100k-row audit holds the GIL in the same process.
- *Feature 002 (from Phase 3)*:
  - Dev DB: migration `0002` was edited in place to add `key_columns`. A database that applied the old `0002` needs `alembic downgrade 0001` then `alembic upgrade head` (this drops its audit rows).
  - Memory: an accepted upload is held about 3× (the spooled temp file, the bytes in memory, and the tmpfs copy). Storage write errors (e.g. ENOSPC once the 256 MiB tmpfs fills) are bare 500s.
  - *Minor*: a 25 MB upload slower than 120 s times out client-side, though the server may still create the job, so a retry duplicates it.
  - *For `agy`*: no 002 task implements the real GCS storage or the Cloud Tasks dispatcher that `plan.md`/`research.md` describe for production, and `GCS_UPLOAD_BUCKET` is not a setting yet.
- *Pydantic gotcha*: in `Annotated[str, ...]` put `Field(pattern=..., max_length=...)` before a `BeforeValidator`; after it, Pydantic still enforces `pattern` but drops it from the generated JSON schema (breaks T048 parity). See `LoginEmail` in `schemas/auth.py`.
- *Minor (polish)*: `describeError` rounds `Retry-After` up to whole minutes, so the 5-second pool-busy 429 reads "Try again in about 1 minute". The registered e-mail handed to `/` lives in router history state, so it re-appears (with the "Account created" notice) after a reload.
- *For `agy`*: `ENV` still defaults to `local`, but `Settings` now fails fast when `K_SERVICE` (set by Cloud Run) is present with `ENV=local`, so a deploy that forgets `ENV` cannot start. Still set `ENV` explicitly in the Cloud Run spec.
- *Session UX (polish)*: a reload loses the in-memory session (accepted, see `plan.md` debt). When a renewal is refused the user is sent back to `/` with no explanation ("Your session has ended" notice is not built). Refresh tokens that are expired or revoked for longer than `REFRESH_TOKEN_RETENTION_DAYS` are deleted by the Feature 005 sweep. `refresh_session` does not revoke the rest of the token family when a rotated token is replayed (single-use only, as specified).
- *For `agy`*: expired demo users and their refresh tokens are deleted by the Feature 005 sweep after `DEMO_USER_RETENTION_HOURS`. The first `POST /demo` after a server start took ~2.4s locally (lazy engine/connection plus Argon2), close to the 3s target, and a Cloud Run + Neon cold start will exceed it; the frontend times out at 15s.
- *Optional hardening (reviewer minor)*: no DB CHECK enforces the non-empty Argon2id `hashed_password` (the other reviewer items — `iat` leeway, `ErrorCode` in `core`, engine disposal on shutdown — landed in `0b3ceaf`).
- *ORM gotcha*: `User` and `RefreshToken` declare no `relationship()`, so the unit of work cannot infer FK order. Flush the parent row before adding its child (see `create_demo_session`), or ask `agy` to add the relationship.
- *Maintenance*: after changing backend dependencies run `uv lock` in `backend/` and commit `uv.lock` (the Dockerfile uses `uv sync --frozen --no-dev`; `jsonschema`/`pyyaml` are dev-only). Keep the `ruff==` pin in `pyproject.toml` in lockstep with the ruff rev in `.pre-commit-config.yaml` (`test_pre_commit_ruff_rev_is_the_ruff_pinned_for_ci`; a Dependabot ruff bump fails it until the rev is bumped too). The frontend's CSP is rendered from the API origin at build time (polish P2).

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
   - **Playwright MCP (`@playwright/mcp`)**:
     - Use the Playwright MCP server for accessibility tree inspection, real browser navigation, and end-to-end frontend flow validation (`frontend/src/pages/*`).
     - Mandatory to trigger for phase checkpoint validations involving user interaction (e.g., login/registration forms, 401/409/429 error feedback, session banners, and mobile responsiveness).
     - Prioritize assertions and interactions driven by the accessibility tree (roles, accessible names) rather than fragile CSS selectors or raw visual snapshots.
3. **Before every commit**: Run the §5 gates for the area touched; never commit `.env` or secrets; do not bypass pre-commit hooks once T006 lands. Commit messages in English; reference task IDs (e.g. `feat(auth): [T014] implement security primitives`).
4. **Don't start the next phase** until the current phase's checkpoint passes. US1 (MVP) is validated by Scenario 1 in `quickstart.md`.
5. **Keep this file current**: After each phase completes, update §6 (progress table, next action) and remove resolved items from §8.
