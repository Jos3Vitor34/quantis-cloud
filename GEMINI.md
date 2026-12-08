# GEMINI.md — Quantis Cloud Architect Context & Operational Guide

> Last synced: 2026-12-08 (Features 001–005, Polish Group 1, and pt-BR UI are merged and live in production; see §5). If this file disagrees with the codebase, `specs/` and production code win — then update this file. Phase-by-phase history lives in `git log` (PRs #1–#25) and each feature's `specs/00N-*/` folder.

## 1. Role & Boundaries (Constitution v1.1.0, Principle IV)
- **Architect & Spec Owner (`agy` — Antigravity Gemini)**: Operates with **GitHub Spec Kit** (`.specify/`, `.agents/skills/`) and **Global Agent Skills** (`~/.gemini/antigravity-cli/skills/`). Exclusively owns `specs/` (`domain.md`, `openapi.yaml`, `spec.md`, `plan.md`, `research.md`, `data-model.md`, `tasks.md`), GCP IAM/FinOps policies, Vertex AI prompt architecture, and phase/PR security & contract sign-off reviews. **Never writes application code in `backend/` or `frontend/`.**
- **Builder & Executor (`claude` — Claude Code)**: Operates under the **Superpowers framework** with strict Red-Green-Refactor TDD. Consumes `specs/` read-only (only ticking `[x]` in `tasks.md`), owns `backend/`, `frontend/`, `tests/`, terminal workflows, and `CLAUDE.md`. User-directed polish/UI work outside Spec Kit lives in `docs/superpowers/{specs,plans}/`.
- **Language**: 100% English for all repository artifacts (code, schemas, specs, tests, commits, comments, docs). User-facing Portuguese UI copy (`frontend/src/i18n/ptBR.ts`) is product content. Communicate with the user in Portuguese when addressed in Portuguese.

## 2. Sources of Truth
| Artifact | Location |
| :--- | :--- |
| Constitution | `.specify/memory/constitution.md` (`v1.1.0`, Webhooks/`WebhookLog` retired) |
| Domain invariants | `specs/domain.md` (`User`, `RefreshToken`, `AuditJob`, `Anomaly`, `TransactionBatchEvaluation`, `FlaggedTransactionAnomaly`) |
| Canonical API contract | `specs/openapi.yaml` (OpenAPI 3.1 — 19 operations, 17 `ErrorCode` values) |
| Feature specs & plans | `specs/001-*` through `specs/005-*` (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `tasks.md`, `contracts/openapi.yaml`) |
| Polish / UI design docs | `docs/superpowers/{specs,plans}/` (Polish Group 1 & pt-BR UI) |
| Builder protocol | `CLAUDE.md` (runtime gotchas, test harness, local stack commands) |

## 3. Core Architecture & Constitutional Guardrails
- **Stack**: Backend `quantis-api` (Python 3.12, FastAPI, Pydantic v2 `.model_dump()`, SQLAlchemy 2.0 async + `asyncpg`, Alembic, `pwdlib[argon2]`, `PyJWT`, Pandas/NumPy/OpenPyXL, `google-genai`, `google-cloud-{storage,tasks}`); Frontend `quantis-web` (React 18, TypeScript 5 strict, Vite, Tailwind v4, React Router, Vitest, Playwright); PostgreSQL 16+ (Neon Serverless in prod, Docker Compose locally).
- **Contract-First & TDD**: Update `specs/domain.md` and `specs/openapi.yaml` before implementation. FastAPI schemas and TS types must mirror `specs/openapi.yaml` 1:1 (verified by contract tests). Red-Green-Refactor TDD is mandatory.
- **Deterministic Math + AI Guardrail**: All statistical checks (Benford, IQR, Modified Z, duplicates, missing values, formula injection, batch rules) run deterministically in Python. Vertex AI (`gemini-4-hydrogen` @ `GCP_LOCATION=global`, `thinking_level=LOW`) only writes executive narrative/reconciled explanations; numeral guards refuse any hallucinated figure and fall back safely to deterministic output.
- **Security by Design**: Zero hardcoded secrets (`.env` git-ignored, Secret Manager in prod, pre-commit `gitleaks` + `ruff`). Argon2id (`t=3, m=65536, p=4`, `Semaphore(2)` + 2 s timeout). `HS256` access JWT (15 min) + single-use SHA-256-hashed opaque refresh tokens (`SELECT ... FOR UPDATE` rotation). Formula injection neutralization (`'`-prefix + `data_type="s"`), magic-byte validation, and right-to-left `X-Forwarded-For` (`TRUSTED_PROXY_HOPS`) sliding-window rate limits.
- **GCP FinOps & Migrations**: Budget < $10/month ($5 alert). Cloud Run `us-central1` (`min-instances=0`, `max-instances=2`), 30-day GCS lifecycle, Artifact Registry keeps last 2 images, Cloud Scheduler within 3-job Free Tier. **Forbidden**: Cloud SQL, Memorystore/Redis, Global HTTP LB, Cloud Armor. Alembic migrations after `0004` are **expand-only** (enforced by `test_migration_safety.py`).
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

## 5. Current Project & Production State (2026-12-08)
All planned features and initial polish are merged on `main` (`220516f`, PRs #1–#25) and deployed. Open PRs: Dependabot #19 (`google-genai` 1.75 -> 3.7 major) and #26 (`@types/node` 26).

| Scope | Status | Summary |
| :--- | :--- | :--- |
| `001-auth-and-demo-session` | Complete & Signed Off (53/53) | Register/login/demo/refresh/logout/me, 1 h demo TTL, Argon2id + IP rate limits |
| `002-spreadsheet-audit-engine` | Complete & Signed Off (47/47) | CSV/XLSX validation, async statistical engine (Benford, IQR, Modified Z, injection), 2 demo samples |
| `003-executive-reporting-engine` | Complete & Signed Off (39/39) | Vertex AI executive report + numeral guard/fallback, highlighted XLSX export, GCS + Cloud Tasks |
| `004-automated-cloud-delivery-anomaly-detection` | Complete & Signed Off (33/33) | Keyless WIF `ci.yml`/`cd.yml`, `/health`, transaction batch anomaly detection + risk scoring, 2 sample batches |
| `005-operational-hardening-and-lifecycle` | Complete & Signed Off (20/20) | OIDC hourly maintenance sweep, CORS-free JSON signed-URL export, bounded sync batch slot, 002 hardening, migration-safety gate |
| Polish Group 1 & pt-BR UI (PR #7) | Complete & Signed Off (2026-12-08) | Right-to-left `X-Forwarded-For`, `AppError`, Dependabot/CI guardrails (PRs #23–#25), templated CSP/OG tags, Playwright E2E, EN/pt-BR UI (pt-BR audit terminology ratified) |

**Production Snapshot (`quantis-cloud-jvf` / `us-central1`)**:
- API `https://quantis-api-23zbepah7a-uc.a.run.app` running `gemini-4-hydrogen` (`GCP_LOCATION=global`, `VERTEX_AI_ENABLED=true`, 35 s timeout, 8,192 tokens).
- Cloud Scheduler `quantis-maintenance-sweep` (`0 * * * *`, OIDC as `quantis-api-runner@quantis-cloud-jvf.iam.gserviceaccount.com`) targets `POST /api/v1/internal/maintenance/sweep`.
- **2026-12-08**: Granted `roles/iam.serviceAccountUser` to `quantis-api-runner` on itself (fixed Cloud Tasks OIDC 403 `iam.serviceAccounts.actAs`). Live demo upload (`demo_ledger_anomalies.csv` -> COMPLETED, 12 findings) and async batch (`sync=false` -> COMPLETED, `INTELLIGENT`, `gemini-4-hydrogen`, score 38.6 MODERATE) verified end-to-end.
- **Remaining ops checks**: set GitHub repo variable `SITE_URL` (OG tags) and verify spoofed `X-Forwarded-For` no longer resets `/demo` rate limits.

## 6. Triaged Architect Decisions & Backlog (2026-12-08)
- **Resolved & Signed Off**: Polish Group 1 + pt-BR UI approved; pt-BR audit terminology (`achado`, `anomalia`, `exposição financeira`, `valor atípico`, `Lei de Benford`, `lote`, `sinalizado`) ratified as product content; idempotent `200` `/logout` on already-revoked tokens documented in `specs/openapi.yaml`.
- **High Priority (Next Hardening / Polish Group 2)**:
  1. Remove unused `google-cloud-aiplatform` from `backend/pyproject.toml` + `uv.lock` (`google-genai` suffices; shrinks Cloud Run image & cold start).
  2. Fix Benford header-token false suppression on monetary columns (`invoice_amount`, `amount_due`, `account_balance`).
  3. Refine numeral-guard allow-list (fiscal years, tiers, time/unit phrases, clean count `N - flagged`, reconciled batch score) to cut unnecessary AI fallbacks.
  4. Cloud Tasks hardening: cache Google OIDC certs, set explicit `dispatch_deadline` (`600s`) aligned with Cloud Run timeout (`>= 600s`), and optional deterministic task names.
- **Medium Priority (Follow-up Polish)**:
  - Audit engine: stop flagging benign structured refs (`=SUM(Table1[Amount])`) as `CRITICAL`; handle Excel error literals (`#DIV/0!`) without forcing column to `CATEGORICAL`; align `row_index` with physical sheet row numbers.
  - Session & UX: show seconds when `Retry-After < 60s`; show session-expired notice on redirect to `/`; add refresh-token `family_id` (expand-only migration) to revoke token family on replay.
- **Low Priority / Accepted Trade-offs**:
  - Keep Neon direct host at `max-instances=2` (migrate API runtime to Neon `-pooler` + `statement_cache_size=0` only if scaling beyond ~4 instances).
  - Keep in-memory tokens (reload clears session by security design); accept demo cold start > 3 s under `min-instances=0` FinOps guardrail; skip `LOCAL_UPLOAD_DIR` ownership checks (dev-only); defer decimal-comma CSV parsing, batch non-ISO dates, and structured `OSError` storage wrapping.

## 7. Operational Guidelines
1. **Docs first (`.agents/rules`)**: Query Context7 MCP (`resolve-library-id` -> `query-docs`) before authoring specs or reviewing FastAPI, Pydantic v2, SQLAlchemy 2.0, React/TS/Tailwind, or GCP SDK patterns.
2. **Verification gates** (checked during PR/phase sign-off):
   - Backend (`backend/`): `pytest -v` (~2,480 tests, coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`.
   - Frontend (`frontend/`): `npm run lint`, `npx tsc --noEmit`, `npx vitest run` (~466 tests), `npm run test:e2e`.
3. **Keep this file concise**: Update §5–§6 when features or sign-offs land, and prune resolved items instead of appending phase logs.
