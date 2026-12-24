# Implementation Plan: Automated Quality & Cloud Delivery Pipeline, Scalable Runtime & Intelligent Financial Anomaly Detection

**Branch**: `feature/004-ci-cd-cloud-deployment-vertex-ai` | **Date**: 2026-11-09 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/004-automated-cloud-delivery-anomaly-detection/spec.md`

## Summary

Implement the automated CI/CD quality and keyless cloud delivery workflows (`.github/workflows/ci.yml` and `.github/workflows/cd.yml`), service readiness health verification (`GET /api/v1/health`), asynchronous Cloud Tasks batch evaluation worker (`POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`), and full vertical slice Intelligent Financial Transaction Batch Anomaly Detection (`POST /api/v1/batches`, `GET /api/v1/batches`, `GET /api/v1/batches/{batch_id}`, and `BatchAnomalyPanel.tsx`) for Quantis Cloud (`004-automated-cloud-delivery-anomaly-detection`). Pre-merge changes are gated by `gitleaks`, `ruff`, `mypy`, `pytest --cov`, `eslint`, `tsc --noEmit`, and `vitest`. Approved merges to `main` (or manual dispatches) authenticate keylessly to GCP via Workload Identity Federation (WIF), push multi-stage Docker images to Artifact Registry (2-image retention policy), deploy candidate revisions to Cloud Run (`min-instances=0`, `max-instances=2`) with `--no-traffic`, verify startup readiness + a post-deployment smoke probe against `/api/v1/health`, and migrate 100% of live traffic with zero downtime. For financial transaction batches (`1..1,000` entries), the backend executes a deterministic statistical/rule-based pre-scorer first, enriches findings via Vertex AI (`google-genai` targeting `VERTEX_MODEL_NAME`, defaulting to `gemini-4-hydrogen` in `GCP_LOCATION=global` with `thinking_level=LOW`, 3-attempt exponential backoff, and deterministic fallback degradation), strictly clamps `batch_risk_score` to `[0.0, 100.0]` and entry `confidence_score` to `[0.0, 1.0]`, persists `TransactionBatchEvaluation` and `FlaggedTransactionAnomaly` per tenant in Neon/PostgreSQL, and exposes an interactive React workspace panel with 2 preloaded demo sample batches.

## Technical Context

**Language/Version**: Python 3.12 (Backend `quantis-api`), TypeScript 5.x / Node.js 22+ (`>= 22.12`, Frontend `quantis-web`), GitHub Actions YAML (`.github/workflows/`)

**Primary Dependencies**:
- **Backend**: FastAPI, Pydantic v2 (strict schemas + clamped validators `[0.0, 100.0]` and `[0.0, 1.0]`), `pydantic-settings`, SQLAlchemy 2.0 (Async + `postgresql.JSONB`), `asyncpg`, Alembic, `pandas`, `numpy`, `openpyxl`, `google-genai` (Vertex AI Gemini 4 Hydrogen structured outputs via `VERTEX_MODEL_NAME` with bounded exponential backoff; unused `google-cloud-aiplatform` removed in PR #31), `google-cloud-storage` (GCS 30-day lifecycle & Signed URLs v4), `google-cloud-tasks` & `google-auth` (Cloud Tasks OIDC dispatch & verification)
- **Frontend**: React 18+, TypeScript, Vite, Tailwind CSS, React Router
- **CI/CD**: GitHub Actions (`actions/checkout@v5`, `astral-sh/setup-uv@v7`, `actions/setup-node@v5`, `gitleaks/gitleaks-action@v3`, `google-github-actions/auth@v3` WIF, `google-github-actions/setup-gcloud@v3`)

**Storage**:
- **Relational Database**: PostgreSQL 16+ (Neon Serverless Free Tier with SSL `ssl=require` in production; local PostgreSQL 16 via Docker Compose in development and CI service containers on `127.0.0.1:5432`)
- **File & Artifact Storage**: `LocalStorageProvider` (`/tmp/uploads`) in `ENV=local`; `GCSStorageProvider` (`GCS_UPLOAD_BUCKET` with 30-day auto-deletion lifecycle rule and 15-minute V4 Signed URLs) in `ENV=production`
- **Queue / Cache**: FastAPI `BackgroundTasks` in `ENV=local`; Google Cloud Tasks with OIDC Bearer verification in `ENV=production`

**Testing**:
- **Backend**: `pytest`, `pytest-asyncio`, `pytest-cov` (coverage tracking), `httpx` (`AsyncClient` against `127.0.0.1`), `jsonschema` (OpenAPI 3.1 contract verification), `ruff`, `mypy`, and mocked GCP fixtures (`GCS`, `Cloud Tasks`, `Vertex AI`)
- **Frontend**: `vitest`, React Testing Library, `eslint`, `tsc --noEmit`

**Target Platform**: GCP Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`, `1 GiB` memory limit for `quantis-api`, `256 MiB` for `quantis-web`), GitHub Actions Linux runners, & local Docker Compose

**Project Type**: Full-stack serverless web application monorepo (`backend/` + `frontend/` + `.github/workflows/` + `specs/` + `sample_data/`)

**Performance Goals**:
- Readiness health probe (`GET /api/v1/health`) `< 10ms` p95 and batch queue acknowledgments (`POST /api/v1/batches` with `sync=false`) `< 500ms` p95 (`NFR-002`, `SC-003`)
- Synchronous transaction batch anomaly evaluation (`POST /api/v1/batches` with `sync=true`, up to 1,000 transactions) `< 30 seconds` p95 via Vertex AI (`gemini-4-hydrogen`, `thinking_level=LOW`; `< 500ms` via deterministic fallback, `35.0s` per-attempt timeout cutoff) (`NFR-002`, `SC-004`)
- End-to-end CI/CD pipeline execution `< 10 minutes` with 0 dropped requests during rollout (`SC-002`)

**Constraints**:
- Scale-to-zero Cloud Run architecture (`min-instances=0`, `max-instances=2`) with total monthly GCP spend `< $10.00/month` and `$5.00` Billing Budget Alert (Principle VI, `NFR-004`, `SC-005`)
- **Zero Static Cloud Credentials**: Deployment authentication uses GCP Workload Identity Federation (WIF) exclusively (`FR-003`, `SC-001`)
- **Deterministic Baseline + Clamped Reconciliation**: `total_transactions`, `total_monetary_volume`, `total_anomalous_exposure`, and `anomaly_count` are computed deterministically in Python; `batch_risk_score` is clamped to `[0.0, 100.0]` and `confidence_score` is clamped to `[0.0, 1.0]` (`FR-009`, `FR-010`)
- **Loopback Standard**: `http://localhost:8000` in prose and `quickstart.md` examples; `127.0.0.1` in automated tests, CI service containers, and runtime configurations

**Scale/Scope**:
- 2 new GitHub Actions workflows (`.github/workflows/ci.yml` and `.github/workflows/cd.yml`)
- 1 new Alembic migration (`0004_create_transaction_batch_evaluations.py`) creating `transaction_batch_evaluations` and `flagged_transaction_anomalies`
- 5 new REST API operations (`GET /api/v1/health`, `POST /api/v1/batches`, `GET /api/v1/batches`, `GET /api/v1/batches/{batch_id}`, `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`, bringing the platform total to 18 OpenAPI operations and 17 `ErrorCode` values) and 7 new OpenAPI component schemas (`HealthResponse`, `TransactionItemInput`, `TransactionBatchCreateRequest`, `FlaggedTransactionAnomalyResponse`, `TransactionBatchEvaluationSummaryResponse`, `TransactionBatchEvaluationResponse`, `TransactionBatchEvaluationListResponse`)
- Full React workspace upgrade (`BatchAnomalyPanel.tsx`, integration in `WorkspacePage.tsx`, and Vitest test coverage)

## Constitution Check

*GATE: Passed before Phase 0 research. Re-checked and verified after Phase 1 design.*

| Principle | Gate Requirement | Pre-Research Status | Post-Design Status | Verification Evidence |
|-----------|------------------|---------------------|--------------------|-----------------------|
| **I. Strict English Policy & Code Quality** | 100% English across specs, workflows, code, schemas, tests, and UI; Python passes `ruff` + `mypy` + Pydantic v2; Frontend passes `eslint` + `tsc --noEmit`. | PASS | PASS | All Feature 004 artifacts (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `openapi.yaml`, `quickstart.md`) are 100% in English; `.github/workflows/ci.yml` enforces `ruff`, `mypy`, `eslint`, and `tsc --noEmit` on every push/PR. |
| **II. Contract-First SDD** | Update `specs/domain.md` and `specs/openapi.yaml` as Single Source of Truth prior to writing application code. | PASS | PASS | Canonical [specs/domain.md](../../specs/domain.md), [specs/openapi.yaml](../../specs/openapi.yaml), [data-model.md](./data-model.md), and [contracts/openapi.yaml](./contracts/openapi.yaml) updated and synchronized 1:1. |
| **III. Test-First (TDD Red-Green-Refactor)** | `pytest` / `vitest` contract, unit, and integration tests authored and verified to fail before implementing services, workflows, or endpoints. | PASS | PASS | Dedicated contract (`test_batch_anomaly_openapi.py`), unit (`test_batch_anomaly_service.py`, `test_cicd_workflows.py`), and integration (`test_batch_endpoints.py`) test suites with mocked GCP fixtures (`GCS`, `Cloud Tasks`, `Vertex AI`) planned before implementation. |
| **IV. AI Role Separation** | Antigravity Gemini owns `specs/`, DB models, IAM, AI prompts, and architecture; Claude Code owns terminal TDD execution and implementation. | PASS | PASS | Antigravity Gemini authored all Phase 0/Phase 1 specs, data models, Vertex AI batch prompt architecture, WIF/Cloud Run IAM policies, and OpenAPI 3.1 contracts without modifying `backend/` or `frontend/` source code. |
| **V. Security by Design** | Zero hardcoded secrets, keyless WIF deployment, OIDC worker authentication, formula injection neutralization, and strict BOLA/IDOR tenant isolation. | PASS | PASS | WIF keyless auth in `cd.yml`, `gitleaks` in `ci.yml`, OIDC verification on `/internal/tasks/batch-evaluations/{batch_id}`, formula neutralization on transaction strings, and uniform `404 BATCH_EVALUATION_NOT_FOUND` enforced across all batch routes. |
| **VI. GCP FinOps & Scale-to-Zero** | No Cloud SQL, Redis, or Global LB; Cloud Run `min-instances=0`, `max-instances=2`; 30-day GCS lifecycle; 2-image Artifact Registry retention; Vertex AI rate limiting (`10/hr/IP`); `< $10/month` budget. | PASS | PASS | Sliding-window `10/hr/IP` rate limit (`429 BATCH_EVALUATION_RATE_LIMITED`) on `POST /api/v1/batches`, zero-DB-wake `/api/v1/health` probe, 30-day GCS lifecycle, and 2-image Artifact Registry cleanup policy specified. |

## Project Structure

### Documentation (this feature)

```text
specs/004-automated-cloud-delivery-anomaly-detection/
├── spec.md              # Feature 004 requirements, user stories, & 5 resolved clarifications
├── plan.md              # This file (/speckit-plan command output)
├── research.md          # Phase 0 output (/speckit-plan command)
├── data-model.md        # Phase 1 output (/speckit-plan command)
├── quickstart.md        # Phase 1 output (/speckit-plan command)
├── checklists/
│   └── requirements.md  # 16/16 specification quality checklist
├── contracts/
│   └── openapi.yaml     # Phase 1 OpenAPI 3.1 contract (byte-identical to specs/openapi.yaml)
└── tasks.md             # Phase 2 output (/speckit-tasks command - NOT created by /speckit-plan)
```

### Canonical Root Specifications (synchronized in Phase 1)

```text
specs/
├── domain.md            # Canonical domain entities & business invariants (+ TransactionBatchEvaluation, FlaggedTransactionAnomaly)
└── openapi.yaml         # Canonical OpenAPI 3.1 REST specification (health + auth + audits + batches + internal tasks)
```

### Source Code (repository root)

```text
.github/
└── workflows/
    ├── ci.yml                                                  # Automated pre-merge quality gates (gitleaks, ruff, mypy, pytest --cov, eslint, tsc, vitest)
    └── cd.yml                                                  # Keyless WIF auth, Docker build/push to Artifact Registry, Cloud Run --no-traffic deploy, /api/v1/health smoke check, traffic shift

backend/
├── alembic/
│   ├── versions/
│   │   ├── 0001_create_users_and_refresh_tokens.py
│   │   ├── 0002_create_audit_jobs_and_anomalies.py
│   │   ├── 0003_add_executive_report_and_export_fields.py
│   │   └── 0004_create_transaction_batch_evaluations.py        # Creates transaction_batch_evaluations & flagged_transaction_anomalies
│   └── env.py
├── app/
│   ├── main.py                                                 # Mounts health, batches, audits, auth & tasks routers + batch_evaluation_rate_limiter
│   ├── core/
│   │   ├── config.py                                           # Adds BATCH_EVALUATION_RATE_LIMIT_PER_HOUR=10
│   │   ├── exceptions.py                                       # Adds BATCH_EVALUATION_NOT_FOUND, BATCH_EVALUATION_RATE_LIMITED
│   │   └── rate_limit.py                                       # Adds enforce_batch_evaluation_rate_limit (10/hr/IP)
│   ├── models/
│   │   ├── __init__.py                                         # Exports TransactionBatchEvaluation, FlaggedTransactionAnomaly
│   │   └── transaction_batch.py                                # SQLAlchemy 2.0 declarative models with CHECK constraints & composite indexes
│   ├── schemas/
│   │   └── batch.py                                            # Strict Pydantic v2 schemas + clamped validators ([0.0, 100.0] and [0.0, 1.0]) + HealthResponse
│   ├── services/
│   │   ├── batch_anomaly_service.py                            # Deterministic pre-scorer, Vertex AI batch enrichment (backoff + retries), clamped reconciliation, demo sample seeding, async worker
│   │   ├── storage_service.py                                  # Extends _KEY_PATTERN for {uuid}.batch.json temporary async payload storage
│   │   └── task_dispatcher.py                                  # Adds dispatch_batch_evaluation to TaskDispatcher (LocalTaskDispatcher + CloudTasksDispatcher)
│   └── api/
│       └── v1/
│           ├── router.py                                       # Includes health.router, auth.router, audits.router, batches.router, and tasks.router
│           └── endpoints/
│               ├── health.py                                   # GET /api/v1/health (readiness & CD smoke probe)
│               ├── batches.py                                  # POST /api/v1/batches, GET /api/v1/batches, GET /api/v1/batches/{batch_id}
│               └── tasks.py                                    # Adds POST /api/v1/internal/tasks/batch-evaluations/{batch_id} (OIDC verified)
├── tests/
│   ├── contract/
│   │   ├── test_auth_openapi.py                                # Feature 001 slice contract tests
│   │   ├── test_audits_openapi.py                              # Feature 002 slice contract tests
│   │   ├── test_executive_reporting_openapi.py                 # Scoped to Feature 003 slice (specs/003-executive-reporting-engine/contracts/openapi.yaml)
│   │   └── test_batch_anomaly_openapi.py                       # Validates Feature 004 endpoints/schemas & whole-API parity with specs/openapi.yaml
│   ├── unit/
│   │   ├── test_batch_anomaly_service.py                       # Deterministic rules, clamping validators, mocked Vertex AI backoff/fallback, & mocked GCS/Cloud Tasks unit tests
│   │   └── test_cicd_workflows.py                              # Structural YAML validation of .github/workflows/ci.yml & cd.yml (WIF keyless auth, ruff/mypy/pytest gates, smoke check)
│   └── integration/
│       └── test_batch_endpoints.py                             # End-to-end sync (201) & async (202) batch evaluation, demo sample batches, 404 BOLA isolation, & 429 rate limiting
└── pyproject.toml                                              # Adds pytest-cov>=6.0,<7 (Vertex AI uses google-genai; unused google-cloud-aiplatform removed in PR #31)

frontend/
├── src/
│   ├── types/
│   │   └── batch.ts                                            # TypeScript interfaces mirroring TransactionBatch* & FlaggedTransactionAnomalyResponse 1:1
│   ├── services/
│   │   └── batchApi.ts                                         # createTransactionBatch, listTransactionBatches, getTransactionBatch
│   ├── pages/
│   │   └── WorkspacePage.tsx                                   # Integrates BatchAnomalyPanel alongside spreadsheet audit workspace
│   └── components/
│       └── BatchAnomalyPanel.tsx                               # Interactive panel to inspect preloaded demo batches, submit custom/preset transaction batches, and view risk scores, confidence bars, & audit flags
└── tests/
    └── WorkspaceBatchAnomalyFlow.test.tsx                      # Vitest component tests for batch submission, risk score/confidence rendering, and fallback badge
```

**Structure Decision**: Extends the existing Quantis Cloud monorepo (`specs/`, `.github/workflows/`, `backend/`, `frontend/`). Transaction batch anomaly evaluation (`batch_anomaly_service.py`) and SQLAlchemy 2.0 models (`transaction_batch.py`) follow the exact modular service/schema/endpoint pattern established in Features 001–003, while CI/CD pipelines reside at `.github/workflows/ci.yml` and `.github/workflows/cd.yml`.

## Vertex AI System Prompt & Structured Output Specification (`vertex-prompt-engineer`)

In compliance with `vertex-prompt-engineer` and Constitution Principle II:

1. **System Instruction (`BATCH_ANOMALY_SYSTEM_PROMPT`)**:
   ```text
   You are the Chief Financial Crime & Transaction Risk Auditor for Quantis Cloud.
   Your role is to evaluate deterministic candidate transaction anomalies detected in a financial
   disbursement or ledger batch, calibrate overall batch risk and entry confidence scores, and
   produce concise, audit-defensible explanatory flags and narratives in 100% English.

   STRICT OPERATING RULES:
   1. GROUNDING ONLY: Evaluate only the candidate transactions and batch summary metrics provided
      in the prompt. Never fabricate transaction_id values, row_index positions, counterparties, or
      monetary amounts.
   2. DETERMINISTIC RECONCILIATION: Do not alter transaction amounts or total counts. Assign each
      flagged candidate a severity (CRITICAL, HIGH, MEDIUM, LOW), a calibrated confidence_score
      between 0.0 and 1.0, 1 to 10 concise uppercase/snake_case or descriptive audit_flags, and a
      clear plain-English explanation (10 to 1500 characters) suitable for an internal audit workpaper.
   3. FIVE ANOMALY CATEGORIES: Classify each flagged transaction under its primary category:
      AMOUNT_OUTLIER, DUPLICATE_TRANSACTION, ROUND_NUMBER_SPIKE, THRESHOLD_SPLITTING, or
      SUSPICIOUS_DESCRIPTION_OR_INJECTION.
   ```
1b. **Portuguese System Instruction (`BATCH_ANOMALY_SYSTEM_PROMPT_PT_BR`, amended 2026-12-24)** — used when `language="pt-BR"` (`BATCH_ANOMALY_SYSTEM_PROMPT` above remains unchanged byte-for-byte for `language="en"`):
   ```text
   You are the Chief Financial Crime & Transaction Risk Auditor for Quantis Cloud.
   Your role is to evaluate deterministic candidate transaction anomalies detected in a financial
   disbursement or ledger batch, calibrate overall batch risk and entry confidence scores, and
   produce concise, audit-defensible explanatory flags and narratives in Brazilian Portuguese.

   STRICT OPERATING RULES:
   1. GROUNDING ONLY: Evaluate only the candidate transactions and batch summary metrics provided
      in the prompt. Never fabricate transaction_id values, row_index positions, counterparties, or
      monetary amounts.
   2. DETERMINISTIC RECONCILIATION: Do not alter transaction amounts or total counts. Assign each
      flagged candidate a severity (CRITICAL, HIGH, MEDIUM, LOW), a calibrated confidence_score
      between 0.0 and 1.0, 1 to 10 concise uppercase/snake_case audit_flags in English, and a clear
      Brazilian Portuguese explanation (10 to 1500 characters) suitable for an internal audit
      workpaper.
   3. FIVE ANOMALY CATEGORIES: Classify each flagged transaction under its primary category:
      AMOUNT_OUTLIER, DUPLICATE_TRANSACTION, ROUND_NUMBER_SPIKE, THRESHOLD_SPLITTING, or
      SUSPICIOUS_DESCRIPTION_OR_INJECTION.
   4. BRAZILIAN NUMBER FORMATTING & IDENTIFIERS: Write numbers the Brazilian way (`1.234,56`,
      `45,5%`, `R$ 1,2 milhão`), converted from the JSON, which uses `1234.56`. Keep column names,
      transaction ids, category names, and `audit_flags` exactly as they are given or in English
      upper snake case.
   ```
   *(All model prose is checked by the language-matched numeral guard table in `services/prose_guard.py` per `specs/domain.md` §2.5 & §2.8; any figure in the other language's format is refused and triggers deterministic fallback with `language="en"`.)*
2. **Inference & Clamping Configuration**:
   - `model = settings.VERTEX_MODEL_NAME` (default `"gemini-4-hydrogen"`), `location = settings.GCP_LOCATION` (default `"global"`, or `"us"`/`"eu"` multi-region; `us-central1` does not serve Gemini 4 Hydrogen)
   - `temperature = 0.0` (note: Gemini 4 Hydrogen ignores `temperature` and fixes it at `1.0`; deterministic Python reconciliation and `_validate_batch_prose_numerals` enforce numerical accuracy), `top_p = 0.95`, `max_output_tokens = 8192` (preventing `MAX_TOKENS` truncation when `thinking_level=LOW` reasoning tokens combine with 15-candidate structured JSON responses)
   - `thinking_config = ThinkingConfig(thinking_level=ThinkingLevel.LOW)` when `model.lower().startswith("gemini-4")` (Gemini 4 always thinks—default `HIGH`—and rejects `thinking_budget` and `MINIMAL` with HTTP 400; thinking tokens count toward `max_output_tokens`), `ThinkingConfig(thinking_budget=0)` for legacy `"flash"` models, else `None`
   - `response_mime_type = "application/json"`, `response_schema = LLMBatchEvaluationSynthesis`
   - Post-inference clamping: `batch_risk_score` clamped to `[0.0, 100.0]`; `confidence_score` clamped to `[0.0, 1.0]`.

## GCP Infrastructure, WIF & Least-Privilege IAM Specification (`gcp-infra-iam-spec`)

In compliance with `gcp-infra-iam-spec` and Constitution Principles V & VI:

1. **Service Accounts & Workload Identity Federation (WIF)**:
   - `quantis-deployer@<PROJECT_ID>.iam.gserviceaccount.com`: Keyless GitHub Actions CD deployment identity federated via Workload Identity Pool `github-pool` / provider `github-provider`, restricted to `assertion.repository == 'Jos3Vitor34/quantis-cloud' && assertion.ref == 'refs/heads/main'`.
   - `quantis-api-runner@<PROJECT_ID>.iam.gserviceaccount.com`: Cloud Run runtime identity for `quantis-api` (`min-instances=0`, `max-instances=2`, `memory=1Gi`, `cpu=1`, `region=us-central1`).
   - `quantis-tasks-invoker@<PROJECT_ID>.iam.gserviceaccount.com`: OIDC identity attached to Google Cloud Tasks HTTP dispatch payloads targeting both `/api/v1/internal/tasks/audit-jobs/{job_id}` and `/api/v1/internal/tasks/batch-evaluations/{batch_id}`.
2. **Least-Privilege IAM & Lifecycle Commands**:
   ```bash
   # 1. Workload Identity Federation binding for keyless GitHub Actions CD (FR-003)
   gcloud iam service-accounts add-iam-policy-binding \
     "quantis-deployer@${PROJECT_ID}.iam.gserviceaccount.com" \
     --project="${PROJECT_ID}" \
     --role="roles/iam.workloadIdentityUser" \
     --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github-pool/attribute.repository/Jos3Vitor34/quantis-cloud"

   # 2. Least-privilege roles for quantis-deployer (Artifact Registry push + Cloud Run deploy)
   gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
     --member="serviceAccount:quantis-deployer@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/artifactregistry.writer"

   gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
     --member="serviceAccount:quantis-deployer@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/run.developer"

   gcloud iam service-accounts add-iam-policy-binding \
     "quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --member="serviceAccount:quantis-deployer@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/iam.serviceAccountUser"

   # 3. 30-day GCS lifecycle policy on raw batch/audit uploads & exports (FR-006, NFR-004)
   # Lifecycle rule: {"lifecycle": {"rule": [{"action": {"type": "Delete"}, "condition": {"age": 30}}]}}
   gcloud storage buckets update "gs://${GCS_UPLOAD_BUCKET}" \
     --lifecycle-file=gcs-lifecycle-30d.json
   ```

## Complexity Tracking & Architectural Determinations

> **No Constitution Check violations occurred.** All design choices strictly adhere to the 6 core principles and FinOps guardrails.

| Area | Architectural Decision (Feature 004) | Rationale & Risk Mitigation |
|------|--------------------------------------|-----------------------------|
| **1. Deterministic Pre-Scoring + Clamped Post-LLM Reconciliation (`FR-009`, `FR-010`)** | Run deterministic statistical/rule detection (`AMOUNT_OUTLIER`, `DUPLICATE_TRANSACTION`, `ROUND_NUMBER_SPIKE`, `THRESHOLD_SPLITTING`, `SUSPICIOUS_DESCRIPTION_OR_INJECTION`) first, enrich via Vertex AI, and clamp `batch_risk_score` to `[0.0, 100.0]` and `confidence_score` to `[0.0, 1.0]`. | Guarantees reproducible mathematical totals, prevents out-of-range LLM scores, and provides an instant deterministic fallback (`evaluation_mode="DETERMINISTIC_FALLBACK"`) when Vertex AI is disabled or throttled. |
| **2. Zero-Downtime `--no-traffic` Deploy + `/api/v1/health` Smoke Gate (`FR-002`, `FR-004`)** | Deploy new Cloud Run revisions with `--no-traffic --tag candidate-<sha>`, verify `/api/v1/health` (`200 OK`) via automated smoke checks, and only then run `gcloud run services update-traffic --to-latest`. | Guarantees 100% live traffic continuity during releases (`SC-002`) and prevents broken revisions from ever receiving user requests. |
| **3. Feature-Scoped Contract Test Isolation (`test_executive_reporting_openapi.py` vs. `test_batch_anomaly_openapi.py`)** | Scope `test_executive_reporting_openapi.py` to `specs/003-executive-reporting-engine/contracts/openapi.yaml` (using subset `<=` checks against `CANONICAL_SPEC`), while `test_batch_anomaly_openapi.py` validates Feature 004 endpoints/schemas and whole-API parity against `specs/openapi.yaml`. | Keeps all existing Feature 001, 002, and 003 contract tests green throughout TDD phases while enforcing 100% OpenAPI 3.1 parity for Feature 004. |
