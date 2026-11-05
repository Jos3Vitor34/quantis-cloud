# Implementation Plan: Spreadsheet Ingestion & Statistical Auditing Engine

**Branch**: `002-spreadsheet-audit-engine` | **Date**: 2026-10-30 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/002-spreadsheet-audit-engine/spec.md`

## Summary

Implement the spreadsheet ingestion pipeline, deterministic statistical auditing engine, preloaded demo sample seeding, and React audit workspace for Quantis Cloud (`002-spreadsheet-audit-engine`). Authenticated standard analysts (up to **25 MB** / **100,000 rows** / **100 columns**) and 1-Click Recruiter Demo evaluators (up to **5 MB** / **25,000 rows** / **50 columns**) upload `.csv` (auto-detecting `,`, `;`, and `\t` delimiters via `csv.Sniffer`) or `.xlsx` datasets via `POST /api/v1/audits` (`multipart/form-data`). The API synchronously verifies tiered file size limits, binary magic bytes, and XLSX ZIP decompression bounds, stores the raw file via an environment-abstracted `StorageProvider` (`LocalStorageProvider` under `LOCAL_UPLOAD_DIR` `/tmp/uploads` in `ENV=local`; `GCSStorageProvider` stub in `ENV=staging`/`ENV=production` reserved for the subsequent cloud deployment milestone), persists an `AuditJob` (`PENDING`), and dispatches background execution via FastAPI `BackgroundTasks` (zero Redis/Celery dependency; concrete GCP Cloud Tasks OIDC dispatch is scoped to the subsequent cloud deployment milestone). The statistical engine runs in a bounded worker thread (`asyncio.to_thread` guarded by `asyncio.Semaphore(1)` default `AUDIT_WORKER_CONCURRENCY=1` so `512 MiB` Cloud Run instances never OOM on 100k-row workbooks) to sanitize headers, neutralize formula injection (`=`, `+`, `-`, `@` in CSVs and dangerous DDE/external/command formulas in `.xlsx` while evaluating cached values for benign standard `.xlsx` formulas), extract column profiles, and execute 100% deterministic math: **Benford's Law First-Digit Analysis** (with closed-form exact Chi-square goodness-of-fit at $df = 8, \alpha = 0.05$, suppressing identifier/temporal columns, arithmetic sequences, and narrow-range $< 10\times$ span columns), **Outlier Detection** (**Tukey's IQR** fences and MAD-based **Modified Z-Score** $|M_i| > 3.5$ with standard $Z\text{-Score} > 3.0$ fallback), and **Exact & Partial Duplicate Row Identification** (using optional `key_columns` or deterministic identifier-column heuristics that exclude temporal/date tokens and `DATETIME`/`BOOLEAN` columns). Results are stored in PostgreSQL (`audit_jobs` and `anomalies`, capped at 1,000 relational rows per job with exact aggregate totals in `metadata_summary`) and exposed via `GET /api/v1/audits`, `GET /api/v1/audits/{job_id}`, and `GET /api/v1/audits/{job_id}/report` with strict tenant isolation and idempotent preloaded sample audits (`is_sample = true`) for demo sessions.

## Technical Context

**Language/Version**: Python 3.12 (Backend `quantis-api`), TypeScript 5.x / Node.js 20+ (Frontend `quantis-web`)

**Primary Dependencies**:
- **Backend**: FastAPI, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.0 (Async + `postgresql.JSONB`), `asyncpg`, Alembic, `python-multipart` (multipart file/form uploads), `pandas`, `numpy`, `openpyxl`
- **Frontend**: React 18+, TypeScript, Vite, Tailwind CSS, React Router

**Storage**:
- **Relational Database**: PostgreSQL 16+ (Neon Serverless Free Tier with SSL in production; local PostgreSQL via Docker Compose in development)
- **File Storage**: `ENV=local` uses local temporary directory (`LOCAL_UPLOAD_DIR`, `/tmp/uploads`); `ENV=production` uses Google Cloud Storage (`GCS_UPLOAD_BUCKET` with 30-day auto-deletion lifecycle)
- **Queue / Cache**: Zero Redis/Memorystore dependencies (strictly forbidden by Constitution Principle VI)

**Testing**:
- **Backend**: `pytest`, `pytest-asyncio`, `httpx` (`AsyncClient`), `jsonschema` (OpenAPI 3.1 contract verification), `ruff`, `mypy`
- **Frontend**: `vitest`, React Testing Library, `eslint`, `tsc --noEmit`

**Target Platform**: GCP Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`, `512 MiB` memory limit per container instance, Linux containers) & local Docker Compose

**Project Type**: Full-stack serverless web application monorepo (`backend/` + `frontend/` + `specs/` + `sample_data/`)

**Performance Goals**:
- Upload initiation (`POST /api/v1/audits`) response time `< 2 seconds` (`SC-001`)
- Background statistical auditing `< 15 seconds` for 10,000 rows and `< 45 seconds` for 100,000 rows (`SC-002`)
- Job status polling (`GET /api/v1/audits/{job_id}`) latency `< 200ms` p95 (`SC-003`)

**Constraints**:
- Scale-to-zero Cloud Run architecture (`min-instances=0`, `max-instances=2`) with total monthly GCP spend `< $10/month` (Principle VI)
- **Cloud Run Worker Memory Guard**: All spreadsheet parsing runs in `asyncio.to_thread(...)` bounded by `asyncio.Semaphore(1)` (`AUDIT_WORKER_CONCURRENCY=1` default) and tiered row/column caps (`100k rows × 100 cols` standard; `25k rows × 50 cols` demo) so peak table allocations (~229 MiB) never exceed `512 MiB` container memory
- **Neon PostgreSQL Storage Guardrail**: Relational `Anomaly` rows are capped at `MAX_PERSISTED_ANOMALIES_PER_JOB = 1,000` per job (ordered deterministically by severity descending and `row_index` ascending), while exact aggregate totals are always persisted in `AuditJob.metadata_summary`

**Scale/Scope**:
- 2 new relational entities (`AuditJob`, `Anomaly`) + 1 new Alembic migration (`0002_create_audit_jobs_and_anomalies.py`)
- 4 new REST API operations (`POST /api/v1/audits`, `GET /api/v1/audits`, `GET /api/v1/audits/{job_id}`, `GET /api/v1/audits/{job_id}/report`) mirrored in `specs/openapi.yaml`, `specs/domain.md`, and frontend TypeScript interfaces
- 2 preloaded read-only sample `AuditJob` datasets (`is_sample = true`) seeded idempotently for 1-Click Recruiter Demo evaluators
- Full React workspace upgrade (`WorkspacePage.tsx` + upload dropzone, job list, live status polling, and interactive Benford/outlier/duplicate report view)

## Constitution Check

*GATE: Passed before Phase 0 research. Re-checked and verified after Phase 1 design.*

| Principle | Gate Requirement | Pre-Research Status | Post-Design Status | Verification Evidence |
|-----------|------------------|---------------------|--------------------|-----------------------|
| **I. Strict English Policy & Code Quality** | 100% English across specs, code, schemas, tests, and UI; Python passes `ruff` + `mypy` + Pydantic v2; Frontend passes `eslint` + `tsc --noEmit`. | PASS | PASS | All Feature 002 artifacts (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `openapi.yaml`, `quickstart.md`) are 100% in English; static analysis gates defined in `quickstart.md`. |
| **II. Contract-First SDD** | Update `specs/domain.md` and `specs/openapi.yaml` as Single Source of Truth prior to writing application code. | PASS | PASS | Canonical [specs/domain.md](../../specs/domain.md), [specs/openapi.yaml](../../specs/openapi.yaml), [data-model.md](./data-model.md), and [contracts/openapi.yaml](./contracts/openapi.yaml) updated and synchronized. |
| **III. Test-First (TDD Red-Green-Refactor)** | `pytest` / `vitest` contract, unit, and integration tests authored and verified to fail before implementing services or endpoints. | PASS | PASS | Dedicated contract (`test_audits_openapi.py`), unit (`test_file_validator.py`, `test_statistical_engine.py`), and integration (`test_audit_endpoints.py`) test suites planned before implementation. |
| **IV. AI Role Separation** | Antigravity Gemini owns `specs/`, DB models, IAM, and architecture; Claude Code owns terminal TDD execution and implementation. | PASS | PASS | Antigravity Gemini authored all Phase 0/Phase 1 specs, data models, IAM policies, and OpenAPI 3.1 contracts without touching `backend/` or `frontend/` code. |
| **V. Security by Design** | Magic-byte verification, formula injection neutralization (`=`, `+`, `-`, `@`), strict payload size/row limits, tenant isolation. | PASS | PASS | Synchronous magic-byte and ZIP bomb checks (`<= 250 MiB` uncompressed), leading `'` neutralization on formula cells/headers, tiered size/row caps (`25 MB/100k` vs `5 MB/25k`), and `404` BOLA/IDOR isolation designed in `research.md` and `data-model.md`. |
| **VI. GCP FinOps & Scale-to-Zero** | No Cloud SQL, Redis, or Global LB; Cloud Run `min-instances=0`, `max-instances=2`; 30-day GCS lifecycle; `< $10/month` budget. | PASS | PASS | Resolved prompt's Celery/Redis mention via Clarification #1: uses `FastAPI BackgroundTasks` + `/tmp/uploads` in `ENV=local` and `GCP Cloud Tasks` + GCS (30-day lifecycle) in `ENV=production` with zero Redis cost. |

## Project Structure

### Documentation (this feature)

```text
specs/002-spreadsheet-audit-engine/
├── plan.md              # This file (/speckit-plan command output)
├── research.md          # Phase 0 output (/speckit-plan command)
├── data-model.md        # Phase 1 output (/speckit-plan command)
├── quickstart.md        # Phase 1 output (/speckit-plan command)
├── contracts/
│   └── openapi.yaml     # Phase 1 OpenAPI 3.1 contract (mirrored in specs/openapi.yaml)
└── tasks.md             # Phase 2 output (/speckit-tasks command - NOT created by /speckit-plan)
```

### Canonical Root Specifications (synchronized in Phase 1)

```text
specs/
├── domain.md            # Canonical domain entities & business invariants (User, RefreshToken, AuditJob, Anomaly)
└── openapi.yaml         # Canonical OpenAPI 3.1 REST specification (auth + audits)
```

### Source Code (repository root)

```text
backend/
├── alembic/
│   ├── versions/
│   │   ├── 0001_create_users_and_refresh_tokens.py
│   │   └── 0002_create_audit_jobs_and_anomalies.py   # New migration for audit_jobs & anomalies
│   └── env.py
├── app/
│   ├── main.py                                       # Mounts audits router & domain exception handlers
│   ├── core/
│   │   ├── config.py                                 # Adds upload size/row limits, LOCAL_UPLOAD_DIR, worker concurrency
│   │   ├── database.py                               # SQLAlchemy 2.0 AsyncEngine & get_session_factory()
│   │   ├── exceptions.py                             # Adds AUDIT_FILE_TOO_LARGE, AUDIT_FILE_INVALID, AUDIT_JOB_NOT_FOUND, AUDIT_RATE_LIMITED
│   │   └── rate_limit.py                             # Adds upload rate limiter (e.g., 20 uploads/hour/IP)
│   ├── models/
│   │   ├── __init__.py                               # Exports User, RefreshToken, AuditJob, Anomaly
│   │   ├── base.py
│   │   ├── user.py
│   │   ├── refresh_token.py
│   │   ├── audit_job.py                              # AuditJob SQLAlchemy 2.0 model (JSONB metadata_summary)
│   │   └── anomaly.py                                # Anomaly SQLAlchemy 2.0 model (JSONB details)
│   ├── schemas/
│   │   ├── auth.py
│   │   ├── user.py
│   │   └── audit.py                                  # AuditJobResponse, AuditJobListResponse, ColumnProfile, Benford*, AnomalyResponse, AuditReportResponse
│   ├── services/
│   │   ├── auth_service.py
│   │   ├── file_validator.py                         # Magic-byte verification, tiered size check, XLSX ZIP bomb guard
│   │   ├── storage_service.py                        # Local (/tmp/uploads) & GCS storage provider abstraction
│   │   ├── statistical_engine.py                     # Pure deterministic Pandas/NumPy engine: header/formula sanitizer, Benford Chi-square, IQR, Modified Z-Score, exact/partial duplicates
│   │   ├── demo_seed.py                              # Idempotent seeding of preloaded sample AuditJob & Anomaly rows (is_sample = True)
│   │   └── audit_service.py                          # Job creation, background task runner (Semaphore(2) + to_thread), tenant-isolated status & report queries
│   └── api/
│       ├── deps.py
│       └── v1/
│           ├── router.py                             # Includes auth.router and audits.router
│           └── endpoints/
│               ├── auth.py
│               └── audits.py                         # POST /audits, GET /audits, GET /audits/{job_id}, GET /audits/{job_id}/report
├── tests/
│   ├── conftest.py
│   ├── contract/
│   │   ├── test_auth_openapi.py
│   │   └── test_audits_openapi.py                    # Validates /api/v1/audits* responses & schemas against specs/openapi.yaml
│   ├── unit/
│   │   ├── test_file_validator.py                    # Magic bytes, spoofed binaries, tiered size limits, ZIP bomb unit tests
│   │   └── test_statistical_engine.py                # Benford Chi-square, IQR, Modified Z-Score, duplicates, formula neutralization unit tests
│   └── integration/
│       └── test_audit_endpoints.py                   # End-to-end upload -> background processing -> polling -> report & BOLA/IDOR isolation tests
└── pyproject.toml                                    # Adds python-multipart, pandas, numpy, openpyxl

frontend/
├── src/
│   ├── types/
│   │   ├── auth.ts
│   │   └── audit.ts                                  # TypeScript interfaces mirroring AuditJobResponse, AuditReportResponse, Benford*, AnomalyResponse
│   ├── services/
│   │   ├── authApi.ts
│   │   └── auditApi.ts                               # API client: uploadAuditSpreadsheet, listAuditJobs, getAuditJobStatus, getAuditJobReport
│   ├── pages/
│   │   └── WorkspacePage.tsx                         # Full audit workspace: upload panel, job history list, live polling indicator, and report viewer
│   └── components/
│       ├── DemoSessionBanner.tsx
│       ├── AuditUploadForm.tsx                       # Drag-and-drop / file picker (.csv, .xlsx) with tier size indicator & optional key_columns input
│       ├── BenfordChart.tsx                          # First-digit (1..9) observed vs. expected Benford bar visualization & Chi-square badge
│       └── AnomalyTable.tsx                          # Filterable (type/severity) and paginated anomaly findings table
└── tests/
    ├── AuthFlow.test.tsx
    └── WorkspaceAuditFlow.test.tsx                   # Vitest component tests for demo sample display, file upload, polling, and report rendering

sample_data/
└── demo_ledger_anomalies.csv                         # Reference dataset with seeded Benford violation, IQR/MAD outliers, duplicates, and formula string
```

**Structure Decision**: Extends the existing Quantis Cloud monorepo (`specs/`, `backend/`, `frontend/`, `sample_data/`) established in Feature 001. Statistical mathematics are isolated in a pure, deterministic module (`backend/app/services/statistical_engine.py`) decoupled from database/HTTP state so it can be unit-tested in milliseconds and executed safely inside `asyncio.to_thread` worker threads.

## GCP Infrastructure & Least-Privilege IAM Specification (`ENV=production`)

In compliance with `gcp-infra-iam-spec` and Constitution Principles V & VI:

1. **Service Accounts**:
   - `quantis-api-runner@<PROJECT_ID>.iam.gserviceaccount.com`: Attached to the `quantis-api` Cloud Run service (`min-instances=0`, `max-instances=2`, `memory=512Mi`, `cpu=1`, `region=us-central1`).
2. **Least-Privilege IAM Bindings**:
   ```bash
   # Read/write temporary spreadsheet uploads in the dedicated GCS bucket only
   gcloud storage buckets add-iam-policy-binding gs://${GCS_UPLOAD_BUCKET} \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/storage.objectUser"

   # Enqueue background audit jobs in Cloud Tasks
   gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/cloudtasks.enqueuer"

   # Access JWT_SECRET_KEY and DATABASE_URL from Secret Manager
   gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/secretmanager.secretAccessor"
   ```
3. **Cloud Storage Bucket Lifecycle (30-Day Auto-Deletion)**:
   - Bucket `${GCS_UPLOAD_BUCKET}` enforces `uniformBucketLevelAccess = true`, `publicAccessPrevention = "enforced"`, and a lifecycle rule `Delete` when `age >= 30` days.

## Complexity Tracking & Architectural Determinations

> **No Constitution Check violations occurred.** All design choices strictly adhere to the 6 core principles and FinOps guardrails.

| Area | Architectural Decision (Feature 002) | Rationale & Risk Mitigation |
|------|--------------------------------------|-----------------------------|
| **1. Closed-Form Chi-Square $p$-value ($df = 8$) without `scipy`** | Compute $P(\chi^2_8 \ge x) = e^{-x/2}(1 + x/2 + x^2/8 + x^3/48)$ using Python's standard `math.exp`. | For $df = 8$ ($m = df/2 = 4$), the upper-tail survival function of the Chi-Square distribution is a 4-term finite Poisson-gamma polynomial that is mathematically exact to IEEE 754 `float64` precision and avoids adding a ~120 MB `scipy` dependency to the 512 MiB Cloud Run image. |
| **2. Cloud Run Worker Concurrency Guard (`asyncio.Semaphore(1)` + `asyncio.to_thread`) & Tiered Column Caps (`100` / `50`)** | Bound concurrent background audits to 1 per `512 MiB` container instance (`AUDIT_WORKER_CONCURRENCY=1`) and enforce `MAX_COLUMNS_STANDARD=100` / `MAX_COLUMNS_DEMO=50` alongside row limits inside `asyncio.to_thread`. | Prevents a 100k × 25 numeric CSV (~229 MiB peak) or a 200k-column wide CSV from exceeding the `512 MiB` Cloud Run memory limit (`max-instances=2` still gives 2 parallel workers across the service) while keeping the main asyncio event loop responsive (`< 200ms` p95 status polling). |
| **3. Capped Relational Anomaly Persistence (`1,000` rows/job)** | Store exact totals in `AuditJob.metadata_summary` (`JSONB`) and persist up to 1,000 `Anomaly` rows per job ordered deterministically by severity and row index. | Prevents a single 100,000-row upload with thousands of missing cells or duplicates from exhausting the Neon PostgreSQL Free Tier (`0.5 GB` limit) while preserving 100% accurate aggregate counts. |
| **4. Feature-Scoped Contract Test Isolation (`test_auth_openapi.py` vs `test_audits_openapi.py`)** | Scope `backend/tests/contract/test_auth_openapi.py` strictly to `/api/v1/auth/*` operations and Auth component schemas (`specs/001-auth-and-demo-session/contracts/openapi.yaml` verified as the `/api/v1/auth/*` subset of `specs/openapi.yaml`), while `backend/tests/contract/test_audits_openapi.py` validates `/api/v1/audits*` operations, `Audit*`/`Anomaly*` schemas, and `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml` byte-identity with `specs/openapi.yaml`. | Prevents the Contract-First SDD lifecycle (where `specs/openapi.yaml` is updated before Phase 1 code exists) from turning existing Feature 001 contract tests red during Phases 1–5 of Feature 002, preserving zero-regression guarantees on all 51 Auth contract tests. |
| **5. Feature 002 Runtime Boundary vs. Cloud Deployment Milestone (`LocalStorageProvider` + `BackgroundTasks` vs. GCS + Cloud Tasks)** | Feature 002 runtime execution relies on `LocalStorageProvider` (`LOCAL_UPLOAD_DIR`) and FastAPI `BackgroundTasks` bounded by `asyncio.Semaphore(settings.AUDIT_WORKER_CONCURRENCY)` (`1`) + `asyncio.to_thread`. Concrete `GCSStorageProvider` (`GCS_UPLOAD_BUCKET`, `google-cloud-storage`) and GCP Cloud Tasks OIDC worker dispatch are explicitly scoped to a subsequent cloud deployment milestone (`GCSStorageProvider` intentionally raises `NotImplementedError` in Feature 002 and maps missing/unavailable drivers to `503 Service Unavailable` in the cloud storage milestone). | Keeps Feature 002 100% focused on spreadsheet validation, deterministic statistical auditing math, and React workspace delivery without requiring live GCP project credentials or cloud queue provisioning during core feature TDD. |
| **6. Lean Queue Contract (`AuditJob.key_columns` `JSONB`) & Formula Injection vs. Ledger Balances / Benign XLSX Formulas** | Persist caller-supplied `key_columns` (`list[str] \| None`) directly in `audit_jobs.key_columns` (`JSONB`) so background workers receive only `job_id`. Exempt isolated `-` or `+` and `-`/`+` followed strictly by whitespace (GAAP/IFRS zero-balance placeholders) from `FORMULA_INJECTION` detection while prepending `'` to formula-prefixed headers and CSV cells. In `.xlsx` workbooks, exempt standard computational formulas (`=SUM(...)`, `=A2*B2`) from `FORMULA_INJECTION` (evaluating their cached `data_only=True` values when present) while flagging dangerous DDE/external/command formulas (`|`, `!`, `cmd`, `powershell`, `WEBSERVICE`, `FILTERXML`, `HYPERLINK`, `CALL`, `REGISTER.ID`, `RTD`, `EXEC`, `SYSTEM`, `SHELL`, external URIs/paths). | Ensures background queue invocations are lean and idempotent across restarts and prevents alert fatigue / 1,000-row quota exhaustion on financial statements with zero-balance dashes or standard Excel formulas. |
| **7. Post-Phase 4 Analytical Refinements (Temporal Key Exclusion, Benford Sequential/ID Suppression, & CSV Sniffer)** | Exclude `TEMPORAL_TOKENS` and `DATETIME`/`BOOLEAN` columns from inferred partial-duplicate keys (`invoice_date` no longer masks re-billed invoices); suppress Benford analysis (`eligible=False, status="INSUFFICIENT_SAMPLE_SIZE"`) on identifier/temporal columns and arithmetic sequences; auto-detect `,`, `;`, and `\t` CSV delimiters via `csv.Sniffer`. | Eliminates false negatives on re-billed invoices with different dates, eliminates false-positive `BENFORD_VIOLATION` findings on sequential IDs, and supports European/ERP semicolon and TSV exports out of the box. |
