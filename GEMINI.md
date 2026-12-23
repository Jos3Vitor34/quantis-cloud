# GEMINI.md — Quantis Cloud Architect Context & Operational Guide

> Last synced: 2026-12-23 (PRs #1–#53 merged on `main` and live in production; repository is public; Constitution `v2.0.1` amended on `chore/remove-pandas`; see §5). If this file disagrees with the codebase, `specs/` and production code win — then update this file. Phase-by-phase history lives in `git log` and each feature's `specs/00N-*/` folder.

## 1. Role & Boundaries (Constitution v2.0.1, Principle IV)
- **Architect & Spec Owner (`agy` — Antigravity Gemini)**: Operates with **GitHub Spec Kit** (`.specify/`, `.agents/skills/`) and **Global Agent Skills** (`~/.gemini/antigravity-cli/skills/`). Exclusively owns `specs/` (`domain.md`, `openapi.yaml`, `spec.md`, `plan.md`, `research.md`, `data-model.md`, `tasks.md`), GCP IAM/FinOps policies, Vertex AI prompt architecture, and phase/PR security & contract sign-off reviews. **Never writes application code in `backend/` or `frontend/`.**
- **Builder & Executor (`claude` — Claude Code)**: Operates under the **Superpowers framework** with strict Red-Green-Refactor TDD. Consumes `specs/` read-only (only ticking `[x]` in `tasks.md`), owns `backend/`, `frontend/`, `tests/`, terminal workflows, and `CLAUDE.md`. User-directed polish/UI work outside Spec Kit lives in `docs/superpowers/{specs,plans}/`.
- **Language**: 100% English for all repository artifacts (code, schemas, specs, tests, commits, comments, docs). User-facing Portuguese UI copy (`frontend/src/i18n/ptBR.ts`) is product content. Communicate with the user in Portuguese when addressed in Portuguese.

## 2. Sources of Truth
| Artifact | Location |
| :--- | :--- |
| Constitution | `.specify/memory/constitution.md` (`v2.0.1`, Principle V *Bounded Ingestion*, Pandas removed) |
| Domain invariants | `specs/domain.md` (`User`, `RefreshToken`, `AuditJob`, `Anomaly`, `TransactionBatchEvaluation`, `FlaggedTransactionAnomaly`, `VertexDailyUsage`) |
| Canonical API contract | `specs/openapi.yaml` (OpenAPI 3.1 — 19 operations, 18 `ErrorCode` values; single source of all operation/param/field prose) |
| Feature specs & plans | `specs/001-*` through `specs/006-*` (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `tasks.md`, `contracts/openapi.yaml`) |
| Polish / design docs | `docs/superpowers/{specs,plans}/` (polish, pt-BR, warm-up, Night Ledger, resource/load/abuse/retention limits, README/OpenAPI) |
| Builder protocol | `CLAUDE.md` (runtime gotchas, test harness, local stack commands) |

## 3. Core Architecture & Constitutional Guardrails
- **Stack**: Backend `quantis-api` (Python 3.12, FastAPI, Pydantic v2 `.model_dump()`, SQLAlchemy 2.0 async + `asyncpg`, Alembic, `pwdlib[argon2]`, `PyJWT`, NumPy/OpenPyXL, `google-genai`, `google-cloud-{storage,tasks}`); Frontend `quantis-web` (React 18, TypeScript 5 strict, Vite, Tailwind v4, React Router, Vitest, Playwright); PostgreSQL 16+ (Neon Serverless in prod, Docker Compose locally).
- **Contract-First & TDD**: Update `specs/domain.md` and `specs/openapi.yaml` before implementation. FastAPI schemas, TS types, and `/openapi.json` prose (`app/openapi_docs.json`) must mirror `specs/openapi.yaml` 1:1 (verified by contract tests). Red-Green-Refactor TDD is mandatory.
- **Deterministic Math + AI Guardrail**: All statistical checks (Benford, IQR, Modified Z, duplicates, missing values, formula injection, batch rules) run deterministically in Python. Vertex AI (`gemini-4-hydrogen` @ `GCP_LOCATION=global`, `thinking_level=LOW`) only writes executive narrative/reconciled explanations; numeral guards refuse any hallucinated figure and fall back safely to deterministic output.
- **Security by Design**: Zero hardcoded secrets (`.env` git-ignored, Secret Manager in prod, pre-commit `gitleaks` + `ruff`). Argon2id (`t=3, m=65536, p=4`, `Semaphore(2)` + 2 s timeout). `HS256` access JWT (15 min) + single-use SHA-256-hashed opaque refresh tokens (`SELECT ... FOR UPDATE` rotation). Bounded ingestion (`RequestBodyGuard` pre-parse tier/route caps and large-body slots; `LedgerWorkbook` bounded XML/memory parsing, `openpyxl<3.2`), formula injection neutralization (`'`-prefix + `data_type="s"`), magic-byte validation, and right-to-left `X-Forwarded-For` (`TRUSTED_PROXY_HOPS`) sliding-window rate limits.
- **GCP FinOps & Migrations**: Budget < $10/month ($5 alert). Global daily Vertex AI ceiling (`VERTEX_DAILY_ATTEMPT_LIMIT=30` code default / `15` in prod, atomic fail-closed counter in `vertex_daily_usage` via migration `0005`). Cloud Run `us-central1` (`min-instances=0`, `max-instances=2`), 30-day GCS lifecycle + public access prevention, Artifact Registry keeps last 2 images, Cloud Scheduler within 3-job Free Tier. **Forbidden**: Cloud SQL, Memorystore/Redis, Global HTTP LB, Cloud Armor. Alembic migrations after `0004` are **expand-only** (`test_migration_safety.py`).
- **Environment Switch**: `ENV=local` uses `LOCAL_UPLOAD_DIR` + FastAPI `BackgroundTasks`; `ENV=production` uses GCS V4 signed URLs (JSON export contract, 60 s TTL) + Cloud Tasks/Scheduler with OIDC.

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

## 5. Current Project & Production State (2026-12-23)
All core features (`001`–`006`), UI/i18n redesign, operational/security/cost hardening, standard-account retention, and portfolio/OpenAPI docs (PRs #1–#53) are merged on `main`, signed off, and live.

| Scope | Status | Summary |
| :--- | :--- | :--- |
| `001`–`004` Core Platform | Complete & Signed Off | Auth/1 h demo (`001`, 53/53), CSV/XLSX statistical audit engine (`002`, 47/47), Vertex AI reports + highlighted XLSX export + GCS/Cloud Tasks (`003`, 39/39), WIF CI/CD + `/health` + transaction batch anomalies (`004`, 33/33) |
| `005`–`006` Hardening (PR #32) | Complete & Signed Off | OIDC hourly sweep, JSON signed-URL export, bounded sync batch slot, migration-safety gate (`005`, 20/20); Benford monetary eligibility, numeral-guard precision, OIDC cert cache (60 s forced-refetch cooldown), `600s` Cloud Tasks/Run timeout & deterministic task IDs (`006`, 15/15) |
| Polish, pt-BR & Night Ledger (PRs #7, #31, #34) | Merged & Live | Right-to-left `X-Forwarded-For`, `AppError`, CSP/OG tags, Playwright E2E, EN/pt-BR UI + `localizeRules.ts`, `google-cloud-aiplatform` removed, page-load `/health` warm-up, Light/Dark/System themes, tabbed workspaces |
| Resource, Load & Public Readiness (PRs #41–#45) | Complete & Signed Off | `RequestBodyGuard` + `LedgerWorkbook` (`openpyxl<3.2`, shared XML budget, out-of-order/duplicate checks), NUL 422, Constitution `v2.0.0`, k6 `load` CI job, `test_concurrency.py`, §2.9 first-terminal-state-wins & guarded upload cleanup, `SECURITY.md`/`THIRD_PARTY_LICENSES`, CD candidate-tag cleanup |
| Vertex Ceiling & Abuse Limits (PRs #46–#49) | Complete & Signed Off | `vertex_daily_usage` (migration `0005`), atomic fail-closed `VERTEX_DAILY_ATTEMPT_LIMIT=30` (`15` prod), saved AI reports outlive fallbacks (§2.5/§2.10); `/auth/refresh` 60/h/IP, `/export` 10/h/IP (`AUDIT_EXPORT_RATE_LIMITED`), 60 s signed URLs, shared samples keep AI reports under `force=true`, SHA-pinned Actions, nginx `Permissions-Policy` |
| Standard-Account Retention (PRs #50–#51) | Complete & Live | Hourly sweep prunes terminal `is_sample = false`, `users.is_demo = false` audits/batches in order: age (`30` d) -> per-user (`25`/`25`) -> global (`200`/`200`), keeping standard accounts; `MaintenanceSweepResponse` adds `deleted_audit_jobs`/`deleted_batch_evaluations`; registration discloses limits (EN/pt-BR) |
| Portfolio READMEs & OpenAPI Prose (PRs #52–#53) | Complete & Live | EN/pt-BR READMEs reshaped (problem, architecture, trade-offs, Docker quickstart with migrations, limits, roadmap); every operation/param/field described in `specs/openapi.yaml` and served by `/openapi.json` & `/docs` via `app/openapi_docs.json` |
| Remove unused `pandas` (`chore/remove-pandas`) | Ready for Review | Constitution amended to `v2.0.1` (`agy`); `pandas`/`pandas-stubs` removed from `backend/` and `CLAUDE.md` synced |

**Production Snapshot (`quantis-cloud-jvf` / `us-central1`)**:
- **Public repo & IAM (2026-12-22)**: GitHub secret scanning + push protection, private vulnerability reporting, workflow approval for outside forks; WIF `github-provider` scoped to `refs/heads/main`; `quantis-deployer` reads only migration secret; `quantis-api-runner` holds `serviceAccountTokenCreator` only on itself; unused `quantis-backend-sa` disabled.
- **Services**: API `https://quantis-api-23zbepah7a-uc.a.run.app` (`gemini-4-hydrogen` @ `global`, `VERTEX_AI_ENABLED=true`, `VERTEX_DAILY_ATTEMPT_LIMIT=15`, `google-genai` `1.75`, 35 s timeout, 8,192 tokens); Web `https://quantis-web-1025217367368.us-central1.run.app` (`SITE_URL`, 15 s timeout, `Permissions-Policy`).
- **Storage & Scheduler**: GCS upload bucket enforces public access prevention, 30-day lifecycle, 7-day soft delete; Cloud Scheduler `quantis-maintenance-sweep` (`0 * * * *`, OIDC) targets `POST /api/v1/internal/maintenance/sweep` (retention sweep verified live).

## 6. Triaged Architect Decisions & Backlog (2026-12-23)
- **Open Architect Items (`agy`)**:
  - **2-digit Benford's Law (roadmap)**: Only surviving rule from the 2026-12-23 audit-rule review (vendor max-vs-second-largest, round ledger amounts, and invoice-number gaps were measured and dropped).
  - **Visitor-locale AI prose (EN / pt-BR)**: Vertex AI reports/batch assessments stay English even in pt-BR UI (only deterministic rules prose is localized client-side). Localizing AI output requires `locale` in `specs/openapi.yaml`, prompts, and numeral guard (Principle IV).
  - **`google-genai` 3.x upgrade (Dependabot #19 & #38 closed; pinned `<2`)**: `3.0.0` switches HTTP client to `httpx2`, whereas `_is_transient` (`executive_report_service.py`) only retries `httpx.TimeoutException`. Needs an `httpx2` timeout Red test, retry fix, and live `scripts/vertex_smoke_test.py` run.
  - **Export GIL-switch tuning candidate**: During 100k-row XLSX exports on 1 CPU, concurrent status polls stall 1–3.4 s (`sys.setswitchinterval(0.0005)` cut stalls to <= 189 ms with no throughput loss); deferred for its own change.
- **Medium Priority (Follow-up Polish, no `tasks.md` yet)**:
  - Audit engine: stop flagging benign structured refs (`=SUM(Table1[Amount])`) as `CRITICAL`; count Excel error literals (`#DIV/0!`, `#N/A`, `#VALUE!`) as missing in type inference; align `row_index` with physical sheet row numbers.
  - Session & UX: show seconds when `Retry-After < 60s`; show session-expired notice on refused refresh; add refresh-token `family_id` (expand-only migration) to revoke token family on replay.
- **Low Priority / Accepted Trade-offs**:
  - Keep Neon direct host at `max-instances=2` (move runtime to `-pooler` + `statement_cache_size=0` only past ~4 instances); keep in-memory tokens (reload signs out); accept demo cold start > 3 s under `min-instances=0` (softened by page-load `/health` warm-up); skip `LOCAL_UPLOAD_DIR` ownership checks (dev-only); defer decimal-comma CSVs, non-ISO batch dates, and storage `OSError` -> `AppError`.

## 7. Operational Guidelines
1. **Docs & contract prose**: Query Context7 MCP (`resolve-library-id` -> `query-docs`) before authoring specs or reviewing FastAPI/Pydantic/SQLAlchemy/React/GCP patterns. After editing `specs/openapi.yaml` descriptions, sync feature contract copies and remind the builder to run `python -m scripts.sync_openapi_docs`.
2. **Verification gates** (checked during PR/phase sign-off):
   - Backend (`backend/`): `pytest -v` (~2,900 tests, coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`.
   - Frontend (`frontend/`): `npm run lint`, `npx tsc --noEmit`, `npx vitest run` (~555 tests), `npm run test:e2e`.
3. **Keep this file concise**: Update §5–§6 when work lands and prune resolved items instead of appending phase logs.
