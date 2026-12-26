# GEMINI.md — Quantis Cloud Architect Context & Operational Guide

> Last synced: 2026-12-26 (PRs #1–#70 merged on `main` and live in production; repository is public; Constitution `v2.0.1`; see §5). If this file disagrees with the codebase, `specs/` and production code win — then update this file. Phase-by-phase history lives in `git log` and each feature's `specs/00N-*/` folder.

## 1. Role & Boundaries (Constitution v2.0.1, Principle IV)
- **Architect & Spec Owner (`agy` — Antigravity Gemini)**: Operates with **GitHub Spec Kit** (`.specify/`, `.agents/skills/`) and **Global Agent Skills** (`~/.gemini/antigravity-cli/skills/`). Exclusively owns `specs/` (`domain.md`, `openapi.yaml`, `spec.md`, `plan.md`, `research.md`, `data-model.md`, `tasks.md`), GCP IAM/FinOps policies, Vertex AI prompt architecture, and phase/PR security & contract sign-off reviews. **Never writes application code in `backend/` or `frontend/`.**
- **Builder & Executor (`claude` — Claude Code)**: Operates under the **Superpowers framework** with strict Red-Green-Refactor TDD. Consumes `specs/` read-only (only ticking `[x]` in `tasks.md`), owns `backend/`, `frontend/`, `tests/`, terminal workflows, and `CLAUDE.md`. User-directed polish/UI work outside Spec Kit lives in `docs/superpowers/{specs,plans}/`.
- **Language**: 100% English for all repository artifacts (code, schemas, specs, tests, commits, comments, docs). User-facing Portuguese UI copy (`frontend/src/i18n/ptBR.ts`) is product content. Communicate with the user in Portuguese when addressed in Portuguese.

## 2. Sources of Truth
| Artifact | Location |
| :--- | :--- |
| Constitution | `.specify/memory/constitution.md` (`v2.0.1`, Principle V *Bounded Ingestion*, Pandas removed) |
| Domain invariants | `specs/domain.md` (`User`, `RefreshToken`, `AuditJob`, `Anomaly`, `TransactionBatchEvaluation`, `FlaggedTransactionAnomaly`, `VertexDailyUsage`) |
| Canonical API contract | `specs/openapi.yaml` (OpenAPI 3.1 — 21 operations, 20 `ErrorCode` values; single source of all operation/param/field prose) |
| Feature specs & plans | `specs/001-*` through `specs/008-*` (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `tasks.md`, `contracts/openapi.yaml`) |
| Polish / design docs | `docs/superpowers/{specs,plans}/` (polish, pt-BR, warm-up, Night Ledger, resource/load/abuse/retention limits, README/OpenAPI, session notices/follow-ups, structured refs & Excel errors, export stalls, physical row index, `google-genai` 3, Brazilian ledgers, EN/pt-BR AI language, storage unavailable) |
| Builder protocol | `CLAUDE.md` (runtime gotchas, test harness, local stack commands) |

## 3. Core Architecture & Constitutional Guardrails
- **Stack**: Backend `quantis-api` (Python 3.12, FastAPI, Pydantic v2 `.model_dump()`, SQLAlchemy 2.0 async + `asyncpg`, Alembic, `pwdlib[argon2]`, `PyJWT`, NumPy/OpenPyXL, `google-genai` 3 / `httpx2` (`httpx` dev-only), `google-cloud-{storage,tasks}`); Frontend `quantis-web` (React 18, TypeScript 5 strict, Vite, Tailwind v4, React Router, Vitest, Playwright); PostgreSQL 16+ (Neon Serverless in prod, Docker Compose locally).
- **Contract-First & TDD**: Update `specs/domain.md` and `specs/openapi.yaml` before implementation. FastAPI schemas, TS types, and `/openapi.json` prose (`app/openapi_docs.json`) must mirror `specs/openapi.yaml` 1:1 (verified by contract tests). Red-Green-Refactor TDD is mandatory.
- **Deterministic Math + AI Guardrail**: All statistical checks (Benford, IQR, Modified Z, duplicates, missing values, formula injection, batch rules, per-column decimal mark detection & Portuguese headers/BRL inference) run deterministically in Python. Vertex AI (`gemini-4-hydrogen` @ `GCP_LOCATION=global`, `thinking_level=LOW`) writes executive narrative/reconciled explanations in `en` or `pt-BR` (separate cached report column `executive_report_pt_br` & `transaction_batch_evaluations.language` via migration `0008`); per-language numeral guards (`prose_guard.py`) refuse hallucinated or cross-format figures and fall back safely to deterministic English output (client-localized in pt-BR; XLSX exports remain English-only).
- **Security by Design**: Zero hardcoded secrets (`.env` git-ignored, Secret Manager in prod, pre-commit `gitleaks` + `ruff`). Argon2id (`t=3, m=65536, p=4`, `Semaphore(2)` + 2 s timeout). `HS256` access JWT (15 min, `ver` checked against `users.token_version`) + single-use SHA-256-hashed opaque refresh tokens (`SELECT ... FOR UPDATE` rotation, `family_id` replay revocation, 30 d `session_expires_at` via migration `0006`). Bounded ingestion (`RequestBodyGuard` pre-parse tier/route caps and large-body slots; `LedgerWorkbook` bounded XML/memory parsing, `openpyxl<3.2`), formula injection neutralization (`'`-prefix + `data_type="s"`), magic-byte validation, right-to-left `X-Forwarded-For` (`TRUSTED_PROXY_HOPS`) + per-account failed-login sliding-window rate limits, and structured security audit logging (`app.security`).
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

## 5. Current Project & Production State (2026-12-26)
All core features (`001`–`008`), UI/i18n redesign, operational/security/cost hardening, standard-account retention, portfolio/OpenAPI docs, session UX follow-ups, structured-ref / Excel-error audit fixes, export stall tuning, physical row indexing, `google-genai` 3 upgrade, Brazilian ledgers, EN/pt-BR AI prose, and storage failure resilience (PRs #1–#70, including Dependabot bumps #64–#67 and batch-volume wrap #69) are merged & live in production.

| Scope | Status | Summary |
| :--- | :--- | :--- |
| `001`–`004` Core Platform | Complete & Signed Off | Auth/1 h demo (`001`, 53/53), CSV/XLSX statistical audit engine (`002`, 47/47), Vertex AI reports + highlighted XLSX export + GCS/Cloud Tasks (`003`, 39/39), WIF CI/CD + `/health` + transaction batch anomalies (`004`, 33/33) |
| `005`–`006` Hardening (PR #32) | Complete & Signed Off | OIDC hourly sweep, JSON signed-URL export, bounded sync batch slot, migration-safety gate (`005`, 20/20); Benford monetary eligibility, numeral-guard precision, OIDC cert cache (60 s forced-refetch cooldown), `600s` Cloud Tasks/Run timeout & deterministic task IDs (`006`, 15/15) |
| Polish, pt-BR & Night Ledger (PRs #7, #31, #34) | Merged & Live | Right-to-left `X-Forwarded-For`, `AppError`, CSP/OG tags, Playwright E2E, EN/pt-BR UI + `localizeRules.ts`, `google-cloud-aiplatform` removed, page-load `/health` warm-up, Light/Dark/System themes, tabbed workspaces |
| Resource, Load & Public Readiness (PRs #41–#45) | Complete & Signed Off | `RequestBodyGuard` + `LedgerWorkbook` (`openpyxl<3.2`, shared XML budget, out-of-order/duplicate checks), NUL 422, Constitution `v2.0.0`, k6 `load` CI job, `test_concurrency.py`, §2.9 first-terminal-state-wins & guarded upload cleanup, `SECURITY.md`/`THIRD_PARTY_LICENSES`, CD candidate-tag cleanup |
| Vertex Ceiling & Abuse Limits (PRs #46–#49) | Complete & Signed Off | `vertex_daily_usage` (migration `0005`), atomic fail-closed `VERTEX_DAILY_ATTEMPT_LIMIT=30` (`15` prod), saved AI reports outlive fallbacks (§2.5/§2.10); `/auth/refresh` 60/h/IP, `/export` 10/h/IP (`AUDIT_EXPORT_RATE_LIMITED`), 60 s signed URLs, shared samples keep AI reports under `force=true`, SHA-pinned Actions, nginx `Permissions-Policy` |
| Standard-Account Retention & Docs (PRs #50–#54) | Complete & Live | Hourly sweep prunes terminal standard-account work (30 d / 25 per user / 200 global); EN/pt-BR portfolio READMEs + full `/openapi.json` prose via `app/openapi_docs.json`; Constitution `v2.0.1` (`pandas`/`pandas-stubs` removed in PR #54) |
| `007`–`008` Auth Security & Session UX (PRs #55–#58) | Complete & Signed Off | Per-account failed-login limiter (10/15 min), structured security audit log (`app.security`), `quantis-web-runner` (`007`, PR #55); `token_version` + refresh `family_id` replay revocation + 30 d `session_expires_at` (migration `0006`), `/logout-all`, `/change-password`, `AccountSecurityPanel` (`008`, PR #56); session-expired notices, drawer, dialog focus & ended-demo UX (PRs #57–#58) |
| Structured Refs & Excel Errors (PR #59) | Complete & Signed Off | Single-pass `_FORMULA_SPANS` scanner (`file_validator.py`) exempts well-formed in-workbook Table refs and non-`INDIRECT` quoted brackets while keeping external links/DDE `CRITICAL`; whole-cell English/pt-BR Excel error literals (`EXCEL_ERROR_VALUES`) count as missing (`MISSING_VALUE`, `LOW`, literal error in `observed_value`) without breaking numeric columns (verified live in prod) |
| Export Stalls & Demo Seed Lock (PR #61) | Complete & Signed Off | `sys.setswitchinterval(0.0005)` in API lifespan cut concurrent status-poll p95 during 100k-row exports from 784–4,484 ms to 20–63 ms (<1% export overhead) with a 1 s p95 k6 ceiling in CI/CD; `_building_samples` lock prevents concurrent cold-DB sample rebuilds in `demo_seed.py` and `batch_anomaly_service.py` |
| Physical `Anomaly.row_index` (PR #62) | Complete & Signed Off | `Anomaly.row_index` is now the 1-based physical sheet row (header = 1, first data row = 2); expand-only migration `0007` adds internal `audit_jobs.row_index_basis` (`DATA_ROW`/`PHYSICAL`); `SAMPLE_SEED_VERSION` -> `2`; `FlaggedTransactionAnomaly.row_index` unchanged |
| `google-genai` 3.12 & Deps (PRs #63–#67) | Merged & Live | Upgraded to `google-genai>=3.12,<4` + `httpx2>=2.0,<3` (`httpx` dev-only, Dependabot skips `>=4`); `_is_transient` retries `httpx2.TimeoutException`; `test_vertex_sdk.py` exercises both advisors on the real SDK; Dependabot bumps merged (#64–#67) |
| Brazilian Ledgers (PR #68) | Merged & Live | Per-column decimal-mark detection (`_decimal_marks`, file-level tiebreak, `R$` & signed comma literals exempt from formula injection), accent-stripped Portuguese headers (`aliquota` non-monetary, `account` in `PARTY_TOKENS`), BRL inference, prompt numeric normalization (verified live in prod: 12 findings, R$ 284,250.00 exposure) |
| Bilingual AI Prose EN/pt-BR (PR #68) | Merged & Live | `language` (`en` \| `pt-BR`) on `GET /audits/{id}/executive-report` & `POST /batches`; expand-only migration `0008` (`executive_report_pt_br`, `transaction_batch_evaluations.language`); per-language numeral guard (`prose_guard.py`) rejecting cross-format figures; English-only exports & deterministic fallbacks; UI `lang` attrs; verified live in prod (both `pt-BR` samples cached + live `en` Gemini report, 0 refusals) |
| Storage Failure Resilience (PR #70) | Merged & Live | `503 STORAGE_UNAVAILABLE` (`ErrorCode` #20) on `POST /audits`, `POST /batches` (`sync=false`), and unreadable `GET /audits/{id}/export`; `GCSStorageProvider` normalizes `GoogleAPIError`/`GoogleAuthError`/`InvalidResponse`/`DataCorruption` to `OSError` with `(30 s, 10 s)` timeout, 20 s retry deadline, and 30 s signing timeout; export signing failures stream bytes directly, samples bypass storage, orphan clean-up & sweep deletes log without hiding errors or halting the sweep; EN/pt-BR UI copy; upload, queued batch, and fresh/cached export verified live in prod (3,569 backend / 660 frontend tests) |

**Production Snapshot (`quantis-cloud-jvf` / `us-central1`)**:
- **Public repo & IAM (2026-12-22)**: GitHub secret scanning + push protection, private vulnerability reporting, workflow approval for outside forks; WIF `github-provider` scoped to `refs/heads/main`; `quantis-deployer` reads only migration secret; `quantis-api-runner` holds `serviceAccountTokenCreator` only on itself; unused `quantis-backend-sa` disabled.
- **Services**: API `https://quantis-api-23zbepah7a-uc.a.run.app` (`gemini-4-hydrogen` @ `global`, `VERTEX_AI_ENABLED=true`, `VERTEX_DAILY_ATTEMPT_LIMIT=15`, `google-genai` `3.12`, 35 s timeout, 8,192 tokens); Web `https://quantis-web-1025217367368.us-central1.run.app` (`SITE_URL`, 15 s timeout, `Permissions-Policy`).
- **Storage & Scheduler**: GCS upload bucket enforces public access prevention, 30-day lifecycle, 7-day soft delete; Cloud Scheduler `quantis-maintenance-sweep` (`0 * * * *`, OIDC) targets `POST /api/v1/internal/maintenance/sweep` (retention sweep verified live).

## 6. Triaged Architect Decisions & Backlog (2026-12-26)
- **Open Architect Items (`agy`)**:
  - **2-digit Benford's Law (roadmap)**: Only surviving rule from the 2026-12-23 audit-rule review (vendor max-vs-second-largest, round ledger amounts, and invoice-number gaps were measured and dropped).
- **Accepted Trade-offs**:
  - Keep Neon direct host at `max-instances=2` (move runtime to `-pooler` + `statement_cache_size=0` only past ~4 instances); keep unexpected DB-outage plain 500 outside `ErrorResponse` (separate work if ever needed); keep in-memory tokens (reload signs out); accept demo cold start > 3 s under `min-instances=0` (softened by page-load `/health` warm-up); skip `LOCAL_UPLOAD_DIR` ownership checks (dev-only); keep non-ISO 10-char date fallback and `006` numeral-guard edge limits (`120m` horizon vs bare `25m`, `word-` prefix).

## 7. Operational Guidelines
1. **Docs & contract prose**: Query Context7 MCP (`resolve-library-id` -> `query-docs`) before authoring specs or reviewing FastAPI/Pydantic/SQLAlchemy/React/GCP patterns. After editing `specs/openapi.yaml` descriptions, sync feature contract copies and remind the builder to run `python -m scripts.sync_openapi_docs`.
2. **Verification gates** (checked during PR/phase sign-off):
   - Backend (`backend/`): `pytest -v` (~3,500 tests, coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`.
   - Frontend (`frontend/`): `npm run lint`, `npx tsc --noEmit`, `npx vitest run` (~650 tests), `npm run test:e2e`.
3. **Keep this file concise**: Update §5–§6 when work lands and prune resolved items instead of appending phase logs.
