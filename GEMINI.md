# GEMINI.md — Quantis Cloud Architect Context & Operational Guide

> Last synced: 2026-12-22 (Features 001–006, Polish Group 1, pt-BR UI, API warm-up, Night Ledger redesign + review fixes, resource limits & review follow-up, load/concurrency hardening, public readiness, post-launch hardening, daily Vertex AI ceiling, and abuse/cost limits — PRs #1–#49 — are merged on `main` and signed off; standard-account retention spec authored on `feat/standard-account-retention`; see §5). If this file disagrees with the codebase, `specs/` and production code win — then update this file. Phase-by-phase history lives in `git log` (PRs #1–#49) and each feature's `specs/00N-*/` folder.

## 1. Role & Boundaries (Constitution v2.0.0, Principle IV)
- **Architect & Spec Owner (`agy` — Antigravity Gemini)**: Operates with **GitHub Spec Kit** (`.specify/`, `.agents/skills/`) and **Global Agent Skills** (`~/.gemini/antigravity-cli/skills/`). Exclusively owns `specs/` (`domain.md`, `openapi.yaml`, `spec.md`, `plan.md`, `research.md`, `data-model.md`, `tasks.md`), GCP IAM/FinOps policies, Vertex AI prompt architecture, and phase/PR security & contract sign-off reviews. **Never writes application code in `backend/` or `frontend/`.**
- **Builder & Executor (`claude` — Claude Code)**: Operates under the **Superpowers framework** with strict Red-Green-Refactor TDD. Consumes `specs/` read-only (only ticking `[x]` in `tasks.md`), owns `backend/`, `frontend/`, `tests/`, terminal workflows, and `CLAUDE.md`. User-directed polish/UI work outside Spec Kit lives in `docs/superpowers/{specs,plans}/`.
- **Language**: 100% English for all repository artifacts (code, schemas, specs, tests, commits, comments, docs). User-facing Portuguese UI copy (`frontend/src/i18n/ptBR.ts`) is product content. Communicate with the user in Portuguese when addressed in Portuguese.

## 2. Sources of Truth
| Artifact | Location |
| :--- | :--- |
| Constitution | `.specify/memory/constitution.md` (`v2.0.0`, Principle V *Bounded Ingestion*; Webhooks/`WebhookLog` retired) |
| Domain invariants | `specs/domain.md` (`User`, `RefreshToken`, `AuditJob`, `Anomaly`, `TransactionBatchEvaluation`, `FlaggedTransactionAnomaly`, `VertexDailyUsage`) |
| Canonical API contract | `specs/openapi.yaml` (OpenAPI 3.1 — 19 operations, 18 `ErrorCode` values) |
| Feature specs & plans | `specs/001-*` through `specs/006-*` (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `tasks.md`, `contracts/openapi.yaml`) |
| Polish / UI design docs | `docs/superpowers/{specs,plans}/` (Polish Group 1, pt-BR UI, API warm-up, Night Ledger review fixes, resource limits, load/concurrency, daily Vertex AI ceiling, abuse/cost limits) |
| Builder protocol | `CLAUDE.md` (runtime gotchas, test harness, local stack commands) |

## 3. Core Architecture & Constitutional Guardrails
- **Stack**: Backend `quantis-api` (Python 3.12, FastAPI, Pydantic v2 `.model_dump()`, SQLAlchemy 2.0 async + `asyncpg`, Alembic, `pwdlib[argon2]`, `PyJWT`, Pandas/NumPy/OpenPyXL, `google-genai`, `google-cloud-{storage,tasks}`); Frontend `quantis-web` (React 18, TypeScript 5 strict, Vite, Tailwind v4, React Router, Vitest, Playwright); PostgreSQL 16+ (Neon Serverless in prod, Docker Compose locally).
- **Contract-First & TDD**: Update `specs/domain.md` and `specs/openapi.yaml` before implementation. FastAPI schemas and TS types must mirror `specs/openapi.yaml` 1:1 (verified by contract tests). Red-Green-Refactor TDD is mandatory.
- **Deterministic Math + AI Guardrail**: All statistical checks (Benford, IQR, Modified Z, duplicates, missing values, formula injection, batch rules) run deterministically in Python. Vertex AI (`gemini-4-hydrogen` @ `GCP_LOCATION=global`, `thinking_level=LOW`) only writes executive narrative/reconciled explanations; numeral guards refuse any hallucinated figure and fall back safely to deterministic output.
- **Security by Design**: Zero hardcoded secrets (`.env` git-ignored, Secret Manager in prod, pre-commit `gitleaks` + `ruff`). Argon2id (`t=3, m=65536, p=4`, `Semaphore(2)` + 2 s timeout). `HS256` access JWT (15 min) + single-use SHA-256-hashed opaque refresh tokens (`SELECT ... FOR UPDATE` rotation). Bounded ingestion (`RequestBodyGuard` pre-parse tier/route caps and large-body slots; `LedgerWorkbook` bounded XML/memory parsing, `openpyxl<3.2`), formula injection neutralization (`'`-prefix + `data_type="s"`), magic-byte validation, and right-to-left `X-Forwarded-For` (`TRUSTED_PROXY_HOPS`) sliding-window rate limits.
- **GCP FinOps & Migrations**: Budget < $10/month ($5 alert). Global daily Vertex AI ceiling (`VERTEX_DAILY_ATTEMPT_LIMIT=30` code default / `15` in prod, atomic fail-closed counter in `vertex_daily_usage` via migration `0005`). Cloud Run `us-central1` (`min-instances=0`, `max-instances=2`), 30-day GCS lifecycle + public access prevention, Artifact Registry keeps last 2 images, Cloud Scheduler within 3-job Free Tier. **Forbidden**: Cloud SQL, Memorystore/Redis, Global HTTP LB, Cloud Armor. Alembic migrations after `0004` are **expand-only** (enforced by `test_migration_safety.py`).
- **Environment Switch**: `ENV=local` uses `LOCAL_UPLOAD_DIR` + FastAPI `BackgroundTasks`; `ENV=production` uses GCS V4 signed URLs (JSON export contract) + Cloud Tasks/Scheduler with OIDC.

## 4. Agent Skills & Tooling
Proactively invoke centralized **Global Skills** (`~/.gemini/antigravity-cli/skills/`) and project **Spec Kit** workflows (`.agents/skills/`):

| Skill | Responsibility |
| :--- | :--- |
| `spec-feature-architect` | Draft and refine `spec.md`, `plan.md`, `research.md`, and `data-model.md` before handoff |
| `data-model-architect` | Async PostgreSQL schemas, index strategy, expand-only Alembic migration reviews |
| `gcp-infra-iam-spec` | Least-privilege IAM bindings, WIF CI/CD, Cloud Run/GCS/Tasks/Scheduler FinOps specs |
| `vertex-prompt-engineer` | Deterministic Vertex AI system prompts and Pydantic Structured Output schemas |
| `fastapi-async-review` | FastAPI, SQLAlchemy 2.0 async (`selectinload`/event-loop safety), Pydantic v2 review |
| `security-audit` / `security-audit-reviewer` | OWASP API Top 10, BOLA/IDOR, tenant isolation, secret/injection reviews |
| `code-review` | PR/`git diff` review categorized as `[BLOCKER]`, `[WARNING]`, `[NIT]` |
| `speckit-*` & `spec-verifier` (`.agents/skills/`) | Feature lifecycle (`specify`, `clarify`, `plan`, `tasks`, `analyze`, `converge`, `checklist`) and executor sign-off |

## 5. Current Project & Production State (2026-12-22)
Features `001`–`006`, Polish Group 1, pt-BR UI, PR #31 (`google-cloud-aiplatform` removal), API warm-up on page load, PR #34 (Night Ledger UI redesign + review fixes), PRs #41–#42 (resource limits & input hardening), PRs #43–#45 (load/concurrency tests, public readiness, post-launch hardening), PR #46 (daily Vertex AI ceiling), and PRs #48–#49 (abuse/cost limits & production docs) are merged on `main` and signed off.

| Scope | Status | Summary |
| :--- | :--- | :--- |
| `001-auth-and-demo-session` | Complete & Signed Off (53/53) | Register/login/demo/refresh/logout/me, 1 h demo TTL, Argon2id + IP rate limits |
| `002-spreadsheet-audit-engine` | Complete & Signed Off (47/47) | CSV/XLSX validation, async statistical engine (Benford, IQR, Modified Z, injection), 2 demo samples |
| `003-executive-reporting-engine` | Complete & Signed Off (39/39) | Vertex AI executive report + numeral guard/fallback, highlighted XLSX export, GCS + Cloud Tasks |
| `004-automated-cloud-delivery-anomaly-detection` | Complete & Signed Off (33/33) | Keyless WIF `ci.yml`/`cd.yml`, `/health`, transaction batch anomaly detection + risk scoring, 2 sample batches; docs synced post-PR #31 |
| `005-operational-hardening-and-lifecycle` | Complete & Signed Off (20/20) | OIDC hourly maintenance sweep, CORS-free JSON signed-URL export, bounded sync batch slot, 002 hardening, migration-safety gate |
| Polish Group 1, pt-BR UI & PR #31 | Complete & Signed Off (2026-12-08) | Right-to-left `X-Forwarded-For`, `AppError`, Dependabot/CI guardrails, CSP/OG tags, Playwright E2E, EN/pt-BR UI, unused `google-cloud-aiplatform` removed |
| `006-engine-and-tasks-hardening` | Complete & Signed Off (`15/15`, PR #32) | Benford monetary column eligibility, numeral-guard precision, Cloud Tasks OIDC cert cache (60 s forced-refetch cooldown, AC-3.2 amended 2026-12-22) + `600s` deadline/timeout + deterministic task names |
| API warm-up & Night Ledger UI (PR #34) | Merged & Live (2026-12-10) | Page-load `GET /api/v1/health` warm-up; Light/Dark/System themes, tabbed workspaces, `AuthModal`, `SlideOver`, `WorkspaceOutline`, `localizeRules.ts` (pt-BR rules prose) |
| Resource limits & input hardening (PRs #41–#42) | Complete & Signed Off (2026-12-22) | `RequestBodyGuard` (tier-capped demo/standard uploads, large-body slots, OpenAPI `413`/`429`), `LedgerWorkbook` (shared XML node budget, expat EOF flush, out-of-order/duplicate cell & row checks, `openpyxl<3.2`), NUL rejection, nginx gzip, Constitution v2.0.0 |
| Load/concurrency, public readiness & post-launch (PRs #43–#45) | Complete & Merged (2026-12-22) | `load` CI job, `test_concurrency.py`, §2.9 terminal-state immutability & guarded upload cleanup, `SECURITY.md`/`THIRD_PARTY_LICENSES`, CD candidate tag cleanup on failure |
| Daily Vertex AI ceiling (PR #46) | Complete & Signed Off (2026-12-22) | `vertex_daily_usage` (expand-only migration `0005`), atomic fail-closed `VERTEX_DAILY_ATTEMPT_LIMIT=30` (`0` skips DB) across reports and sync/async batches (§2.10); saved AI reports outlive fallbacks with older-shape replacement exception (§2.5) |
| Abuse & cost limits (PRs #48–#49) | Complete & Signed Off (2026-12-22) | `/auth/refresh` 60/h/IP (`429 AUTH_RATE_LIMITED`), `/export` 10/h/IP (`429 AUDIT_EXPORT_RATE_LIMITED`, 18th error code), 60 s signed URLs, shared samples keep AI reports under `force=true`, Actions pinned to commit SHAs, explicit Cloud Run cost flags, nginx `server_tokens off` & `Permissions-Policy` |
| Standard-account retention (`feat/standard-account-retention`) | Spec Ready for TDD (2026-12-22) | Hourly sweep prunes terminal `is_sample = false`, `users.is_demo = false` audits & batches in order: age (`30` d) -> per-user cap (`25`/`25`) -> global cap (`200`/`200`), keeping standard `User` accounts; adds `deleted_audit_jobs` & `deleted_batch_evaluations` to `MaintenanceSweepResponse`; registration screen discloses limits (EN/pt-BR) |

**Production Snapshot (`quantis-cloud-jvf` / `us-central1`)**:
- API `https://quantis-api-23zbepah7a-uc.a.run.app` running `gemini-4-hydrogen` (`GCP_LOCATION=global`, `VERTEX_AI_ENABLED=true`, `VERTEX_DAILY_ATTEMPT_LIMIT=15` in prod vs. `30` code default, `google-genai` `1.75`, 35 s timeout, 8,192 tokens), verified end-to-end without `google-cloud-aiplatform`; GCS upload bucket enforces public access prevention with 30-day lifecycle and 7-day soft delete; `quantis-web` enforces 15 s request timeout and `Permissions-Policy`.
- Cloud Scheduler `quantis-maintenance-sweep` (`0 * * * *`, OIDC as `quantis-api-runner@quantis-cloud-jvf.iam.gserviceaccount.com`) targets `POST /api/v1/internal/maintenance/sweep`.
- **Ops checks closed (2026-12-09)**: repo variable `SITE_URL` set (`https://quantis-web-1025217367368.us-central1.run.app`, the README's live-demo URL); spoofed `X-Forwarded-For` verified live: 10 × 200 then 429 `AUTH_DEMO_RATE_LIMITED` across 11 forged IPs from one client.

## 6. Triaged Architect Decisions & Backlog (2026-12-10)
- **Open Architect Items (`agy`)**:
  - **Visitor-locale AI prose (EN / pt-BR)**: Vertex AI executive reports and batch assessments are currently written in English even in the pt-BR UI (only deterministic rules-engine prose is localized client-side). Supporting localized AI output requires adding `locale` to `specs/openapi.yaml`, Vertex AI prompts, and numeral-guard handling (Principle IV).
  - **`google-genai` 3.x upgrade (Dependabot #19 closed unmerged)**: `3.0.0` switches the SDK HTTP client to `httpx2`, whereas `_is_transient` (`executive_report_service.py`) only retries `httpx.TimeoutException`; client timeouts would skip retries and fall back immediately. Needs a Red test with an `httpx2` timeout, retry fix, and live `scripts/vertex_smoke_test.py` run before merging.
- **Medium Priority (Follow-up Polish, no `tasks.md` yet)**:
  - Audit engine: stop flagging benign structured refs (`=SUM(Table1[Amount])`) as `CRITICAL`; count Excel error literals (`#DIV/0!`, `#N/A`, `#VALUE!`) as missing in type inference; align `row_index` with physical sheet row numbers.
  - Session & UX: show seconds when `Retry-After < 60s`; show session-expired notice when token refresh is refused; add refresh-token `family_id` (expand-only migration) to revoke token family on replay.
- **Low Priority / Accepted Trade-offs**:
  - Keep Neon direct host at `max-instances=2` (migrate API runtime to Neon `-pooler` + `statement_cache_size=0` only if scaling beyond ~4 instances).
  - Keep in-memory tokens (reload clears session by security design); accept demo cold start > 3 s under `min-instances=0` FinOps guardrail (softened by the SPA's one `GET /api/v1/health` per page load); skip `LOCAL_UPLOAD_DIR` ownership checks (dev-only); defer decimal-comma CSV parsing (needs locale detector), batch non-ISO dates, and storage `OSError` -> `AppError` wrapping.

## 7. Operational Guidelines
1. **Docs first (`.agents/rules`)**: Query Context7 MCP (`resolve-library-id` -> `query-docs`) before authoring specs or reviewing FastAPI, Pydantic v2, SQLAlchemy 2.0, React/TS/Tailwind, or GCP SDK patterns.
2. **Verification gates** (checked during PR/phase sign-off):
   - Backend (`backend/`): `pytest -v` (~2,860 tests, coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`.
   - Frontend (`frontend/`): `npm run lint`, `npx tsc --noEmit`, `npx vitest run` (~545 tests), `npm run test:e2e`.
3. **Keep this file concise**: Update §5–§6 when features or sign-offs land, and prune resolved items instead of appending phase logs.
