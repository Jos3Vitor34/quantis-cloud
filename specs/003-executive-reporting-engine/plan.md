# Implementation Plan: Vertex AI Executive Financial Reporting, Highlighted Excel Export & Production Cloud Task Integration

**Branch**: `feat/003-executive-reporting-export` | **Date**: 2026-11-05 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/003-executive-reporting-engine/spec.md`

## Summary

Implement the AI-assisted executive financial reporting advisor, multi-sheet highlighted Excel export engine, production Google Cloud Tasks OIDC worker & 15-minute GCS Signed URL v4 adapters, and React workspace reporting/export UI for Quantis Cloud (`003-executive-reporting-engine`). For any `COMPLETED` `AuditJob` visible to the current tenant (including the 2 preloaded sample audits for `is_demo = true` evaluators), `GET /api/v1/audits/{job_id}/executive-report?force=false` computes deterministic monetary exposure (`total_calculated_financial_exposure`) in Python, invokes Google Vertex AI (`VERTEX_MODEL_NAME`, defaulting to `gemini-4-hydrogen` in `GCP_LOCATION=global` via `google-genai` SDK with `thinking_level=LOW` for `gemini-4*` models and strict Pydantic v2 structured output, or a deterministic structured fallback when Vertex AI is disabled/throttled), reconciles 100% of anomaly and severity counts (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`) against `AuditJob.metadata_summary` to prevent LLM hallucinations, caches the result in `audit_jobs.executive_report` (`JSONB`) for idempotent `< 150ms` subsequent reads, and rate-limits uncached or `force=true` generations to `10/hr/IP` (`429 AUDIT_REPORT_RATE_LIMITED`). `GET /api/v1/audits/{job_id}/export` builds and caches a 3-sheet OpenPyXL `.xlsx` workpaper (`Executive KPI Dashboard`, `Highlighted Audited Data`, `Anomaly Findings Log`) with severity-tiered cell/row fills, borders, embedded cell `Comment` notes across all 7 anomaly classes, and strict `'=cmd` formula injection neutralization, serving a `200 OK` binary stream in `ENV=local` and a `307 Temporary Redirect` to a 15-minute (`900s`) GCS Signed URL v4 in `ENV=production`. Long-running audit execution in `ENV=production` dispatches via Google Cloud Tasks to the OIDC-authenticated worker endpoint `POST /api/v1/internal/tasks/audit-jobs/{job_id}`, falling back cleanly to `FastAPI BackgroundTasks` in `ENV=local`.

## Technical Context

**Language/Version**: Python 3.12 (Backend `quantis-api`), TypeScript 5.x / Node.js 20+ (Frontend `quantis-web`)

**Primary Dependencies**:
- **Backend**: FastAPI, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.0 (Async + `postgresql.JSONB`), `asyncpg`, Alembic, `pandas`, `numpy`, `openpyxl`, `google-genai` (Vertex AI Gemini 4 Hydrogen structured outputs via `VERTEX_MODEL_NAME`), `google-cloud-storage` (GCS Signed URLs v4), `google-cloud-tasks` & `google-auth` (Cloud Tasks dispatch & OIDC token verification)
- **Frontend**: React 18+, TypeScript, Vite, Tailwind CSS, React Router

**Storage**:
- **Relational Database**: PostgreSQL 16+ (Neon Serverless Free Tier with SSL in production; local PostgreSQL via Docker Compose in development using `127.0.0.1` loopback)
- **File & Artifact Storage**: `ENV=local` uses `LocalStorageProvider` (`LOCAL_UPLOAD_DIR` `/tmp/uploads` storing `{job_id}.{csv|xlsx}` and `{job_id}.export.xlsx`); `ENV=production` uses `GCSStorageProvider` (`GCS_UPLOAD_BUCKET` with 30-day auto-deletion lifecycle and 15-minute V4 Signed URLs)
- **Queue / Cache**: Zero Redis/Memorystore dependencies (`FastAPI BackgroundTasks` in `ENV=local`; Google Cloud Tasks with OIDC verification in `ENV=production`)

**Testing**:
- **Backend**: `pytest`, `pytest-asyncio`, `httpx` (`AsyncClient` against `127.0.0.1`), `jsonschema` (OpenAPI 3.1 contract verification), `ruff`, `mypy`
- **Frontend**: `vitest`, React Testing Library, `eslint`, `tsc --noEmit`

**Target Platform**: GCP Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`, `1 GiB` (`1024Mi`) memory limit per container instance, Linux containers) & local Docker Compose

**Project Type**: Full-stack serverless web application monorepo (`backend/` + `frontend/` + `specs/` + `sample_data/`)

**Performance Goals**:
- Executive report synthesis (`GET /api/v1/audits/{job_id}/executive-report`) `< 30 seconds` p95 via Vertex AI (`gemini-4-hydrogen`, `thinking_level=LOW`, `< 500ms` via deterministic fallback) and `< 150ms` p95 on idempotent cached reads (`SC-001`)
- Highlighted multi-sheet Excel export (`GET /api/v1/audits/{job_id}/export`) `< 5 seconds` for 10,000 rows and `< 30 seconds` for 100,000 rows (`SC-003`)
- Zero regression on existing status polling (`GET /api/v1/audits/{job_id}`, `< 10ms` p95 via deferred JSONB columns)

**Constraints**:
- Scale-to-zero Cloud Run architecture (`min-instances=0`, `max-instances=2`) with total monthly GCP spend `< $10/month` and `$5.00` Billing Budget Alert (Principle VI)
- **Zero Raw Math in the LLM**: `total_calculated_financial_exposure`, `total_anomalies`, and `severity_breakdown` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`) MUST be computed deterministically in Python and overwrite any LLM-emitted numbers (`FR-001`, `SC-002`)
- **Cloud Run Worker Memory & Concurrency Guard**: OpenPyXL workbook generation and statistical spreadsheet auditing run inside `asyncio.to_thread(...)` bounded by `worker_slot()` (`AUDIT_WORKER_CONCURRENCY=1` default) so peak CPU/spreadsheet memory (~384 MiB RSS + ~100 MiB `openpyxl` write-only `/tmp` XML spooling) stays safely within the `1 GiB` (`memory=1Gi`) Cloud Run container limit. Executive report synthesis (I/O-bound Vertex AI calls or lightweight JSON fallback) uses a dedicated `report_worker_slot()` (`asyncio.Semaphore(2)`) so report requests never queue behind 100k-row spreadsheet audits or block CPU workers during 15s–47s Vertex AI retries (`SC-001` `< 8s` p95).
- **Loopback Standard (`FR-008`)**: `http://localhost:8000` in prose and `quickstart.md` examples; `127.0.0.1` in automated tests and runtime configurations

**Scale/Scope**:
- 1 new Alembic migration (`0003_add_executive_report_and_export_fields.py`) adding `executive_report`, `executive_report_generated_at`, and `export_storage_key` to `audit_jobs`
- 3 new REST API operations (`GET /api/v1/audits/{job_id}/executive-report`, `GET /api/v1/audits/{job_id}/export`, `POST /api/v1/internal/tasks/audit-jobs/{job_id}`) and 4 new OpenAPI component schemas (`ExecutiveSeverityBreakdown`, `ExecutiveKeyPattern`, `ExecutiveRemediationAction`, `ExecutiveReportResponse`)
- Full React workspace upgrade (`ExecutiveReportPanel.tsx`, export download trigger in `WorkspacePage.tsx`, and Vitest test coverage)

## Constitution Check

*GATE: Passed before Phase 0 research. Re-checked and verified after Phase 1 design.*

| Principle | Gate Requirement | Pre-Research Status | Post-Design Status | Verification Evidence |
|-----------|------------------|---------------------|--------------------|-----------------------|
| **I. Strict English Policy & Code Quality** | 100% English across specs, code, schemas, tests, and UI; Python passes `ruff` + `mypy` + Pydantic v2; Frontend passes `eslint` + `tsc --noEmit`. | PASS | PASS | All Feature 003 artifacts (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `openapi.yaml`, `quickstart.md`) are 100% in English; quality gates documented in `quickstart.md`. |
| **II. Contract-First SDD** | Update `specs/domain.md` and `specs/openapi.yaml` as Single Source of Truth prior to writing application code. | PASS | PASS | Canonical [specs/domain.md](../../specs/domain.md), [specs/openapi.yaml](../../specs/openapi.yaml), [data-model.md](./data-model.md), and [contracts/openapi.yaml](./contracts/openapi.yaml) updated and synchronized 1:1. |
| **III. Test-First (TDD Red-Green-Refactor)** | `pytest` / `vitest` contract, unit, and integration tests authored and verified to fail before implementing services or endpoints. | PASS | PASS | Dedicated contract (`test_executive_reporting_openapi.py`), unit (`test_executive_report_service.py`, `test_excel_exporter.py`, `test_cloud_tasks_and_gcs.py`), and integration (`test_reporting_and_export_endpoints.py`) test suites planned before implementation. |
| **IV. AI Role Separation** | Antigravity Gemini owns `specs/`, DB models, IAM, AI prompts, and architecture; Claude Code owns terminal TDD execution and implementation. | PASS | PASS | Antigravity Gemini authored all Phase 0/Phase 1 specs, data models, Vertex AI prompt architecture, IAM policies, and OpenAPI 3.1 contracts without modifying `backend/` or `frontend/` source code. |
| **V. Security by Design** | Zero hardcoded secrets, OIDC worker authentication, 15-min GCS Signed URLs v4, formula injection neutralization (`'=cmd`), and strict BOLA/IDOR tenant isolation. | PASS | PASS | OIDC token verification on `/internal/tasks/audit-jobs/{job_id}`, 15-minute V4 Signed URLs on `/export`, explicit `'` prefix + `data_type="s"` string forcing on `FORMULA_INJECTION` cells in OpenPyXL, and uniform `404 AUDIT_JOB_NOT_FOUND` enforced across all routes. |
| **VI. GCP FinOps & Scale-to-Zero** | No Cloud SQL, Redis, or Global LB; Cloud Run `min-instances=0`, `max-instances=2`; 30-day GCS lifecycle; Vertex AI rate limiting (`10/hr/IP`); `< $10/month` budget. | PASS | PASS | Sliding-window `10/hr/IP` rate limit (`429 AUDIT_REPORT_RATE_LIMITED`) on uncached/`force=true` executive report synthesis, PostgreSQL JSONB caching for idempotent `$0` reads, and zero Redis dependency. |

## Project Structure

### Documentation (this feature)

```text
specs/003-executive-reporting-engine/
├── spec.md              # Feature 003 requirements, user stories, & 5 resolved clarifications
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
├── domain.md            # Canonical domain entities & business invariants (User, RefreshToken, AuditJob, Anomaly, ExecutiveReport, AuditExportArtifact)
└── openapi.yaml         # Canonical OpenAPI 3.1 REST specification (auth + audits + executive-report + export + internal tasks)
```

### Source Code (repository root)

```text
backend/
├── alembic/
│   ├── versions/
│   │   ├── 0001_create_users_and_refresh_tokens.py
│   │   ├── 0002_create_audit_jobs_and_anomalies.py
│   │   └── 0003_add_executive_report_and_export_fields.py  # Adds executive_report, executive_report_generated_at, export_storage_key
│   └── env.py
├── app/
│   ├── main.py                                             # Mounts audits & tasks routers
│   ├── core/
│   │   ├── config.py                                       # Adds Vertex AI, GCS Signed URL (900s), Cloud Tasks OIDC, & report rate-limit settings
│   │   ├── exceptions.py                                   # Adds AUDIT_JOB_NOT_COMPLETED, AUDIT_REPORT_RATE_LIMITED
│   │   └── rate_limit.py                                   # Adds enforce_executive_report_rate_limit (10/hr/IP on generation)
│   ├── models/
│   │   └── audit_job.py                                    # Adds executive_report (JSONB), executive_report_generated_at, export_storage_key
│   ├── schemas/
│   │   └── audit.py                                        # Adds ExecutiveSeverityBreakdown, ExecutiveKeyPattern, ExecutiveRemediationAction, ExecutiveReportResponse
│   ├── services/
│   │   ├── audit_service.py                                # Defers executive_report on status/list queries; retains upload_key on COMPLETED; integrates TaskDispatcher
│   │   ├── storage_service.py                              # Adds export_key, LocalStorageProvider + concrete GCSStorageProvider with 15-min V4 Signed URLs
│   │   ├── task_dispatcher.py                              # LocalTaskDispatcher (BackgroundTasks) + CloudTasksDispatcher (OIDC HTTP task) & OIDC verifier
│   │   ├── executive_report_service.py                     # Deterministic exposure math, Vertex AI advisor (backoff + timeout), deterministic fallback, 1:1 reconciliation, DB caching
│   │   └── excel_exporter.py                               # 3-sheet OpenPyXL builder (KPI Dashboard, Highlighted Audited Data with Comment notes & '=cmd neutralization, Anomaly Findings Log)
│   └── api/
│       └── v1/
│           ├── router.py                                   # Includes auth.router, audits.router, and tasks.router
│           └── endpoints/
│               ├── audits.py                               # Adds GET /audits/{job_id}/executive-report and GET /audits/{job_id}/export
│               └── tasks.py                                # POST /internal/tasks/audit-jobs/{job_id} (OIDC Bearer verified)
├── tests/
│   ├── contract/
│   │   ├── test_auth_openapi.py                            # Feature 001 slice contract tests
│   │   ├── test_audits_openapi.py                          # Scoped to Feature 002 slice (specs/002-spreadsheet-audit-engine/contracts/openapi.yaml)
│   │   └── test_executive_reporting_openapi.py             # Validates Feature 003 endpoints/schemas & whole-API parity with specs/openapi.yaml
│   ├── unit/
│   │   ├── test_executive_report_service.py                # Exposure math, Vertex AI structured output, hallucination override, backoff & fallback unit tests
│   │   ├── test_excel_exporter.py                          # 3-sheet layout, severity fills/borders/comments, multi-anomaly precedence, & '=cmd formula neutralization unit tests
│   │   └── test_cloud_tasks_and_gcs.py                     # GCSStorageProvider 15-min Signed URL v4, CloudTasksDispatcher, & OIDC token verification unit tests
│   └── integration/
│       └── test_reporting_and_export_endpoints.py          # End-to-end caching, force=true rate limit, demo samples, 404 BOLA isolation, 409 incomplete guard, & 307 vs 200 export tests
└── pyproject.toml                                          # Adds google-genai, google-cloud-storage, google-cloud-tasks, google-auth

frontend/
├── src/
│   ├── types/
│   │   └── audit.ts                                        # Adds ExecutiveSeverityBreakdown, ExecutiveKeyPattern, ExecutiveRemediationAction, ExecutiveReportResponse
│   ├── services/
│   │   └── auditApi.ts                                     # Adds getExecutiveReport(jobId, { force }) and downloadAuditExport(jobId)
│   ├── pages/
│   │   └── WorkspacePage.tsx                               # Integrates ExecutiveReportPanel & "Download Highlighted Excel (.xlsx)" button on completed audits
│   └── components/
│       └── ExecutiveReportPanel.tsx                        # Renders executive summary, financial exposure KPI, reconciled severity badges, key patterns, remediation checklist, & Regenerate button
└── tests/
    └── WorkspaceAuditFlow.test.tsx                         # Extends Vitest suite for executive report rendering, force regeneration, and Excel export download
```

**Structure Decision**: Extends the existing Quantis Cloud monorepo (`specs/`, `backend/`, `frontend/`). Vertex AI narrative synthesis (`executive_report_service.py`), OpenPyXL workbook generation (`excel_exporter.py`), and Cloud Tasks OIDC orchestration (`task_dispatcher.py`) are cleanly modularized inside `backend/app/services/` so each can be unit-tested deterministically without live GCP network calls.

## Vertex AI System Prompt & Structured Output Specification (`vertex-prompt-engineer`)

In compliance with `vertex-prompt-engineer` and Constitution Principle II:

1. **System Instruction (`EXECUTIVE_ADVISOR_SYSTEM_PROMPT`)**:
   ```text
   You are the Chief Audit Executive & Quantitative Financial Risk Advisor for Quantis Cloud.
   Your role is to synthesize deterministic statistical spreadsheet audit metrics into a concise,
   board-ready executive financial risk narrative and prioritized internal control remediation plan.

   STRICT OPERATING RULES:
   1. GROUNDING ONLY: Rely exclusively on the structured statistical audit summary, column profiles,
      Benford's Law Chi-square results, deterministic financial exposure figure, and sample anomaly
      findings provided in the user prompt. Never invent columns, merchants, row numbers, or dollar
      amounts not present in the context.
   2. ZERO RAW ARITHMETIC: Do not recompute anomaly counts or dollar totals. Reference the exact
      `total_detected_anomalies`, `anomaly_counts_by_severity`, `anomaly_counts_by_type`, and
      `total_calculated_financial_exposure` supplied in the prompt.
   3. SEVEN ANOMALY CLASSES: Synthesize risk patterns across the 7 Quantis Cloud anomaly classes
      when present: BENFORD_VIOLATION (artificial number fabrication or threshold splitting),
      OUTLIER_IQR and OUTLIER_MODIFIED_ZSCORE (extreme monetary or quantity spikes),
      DUPLICATE_EXACT and DUPLICATE_PARTIAL (double-posted or re-billed invoices/claims),
      FORMULA_INJECTION (executable spreadsheet payload or external URI/DDE risk), and
      MISSING_VALUE (unrecorded approvers, merchants, or control fields).
   4. EXECUTIVE TONE: Write in clear, authoritative, 100% English financial audit prose suitable for
      a CFO, Audit Committee, or External Auditor workpaper cover memo.
   ```
1b. **Portuguese System Instruction (`EXECUTIVE_ADVISOR_SYSTEM_PROMPT_PT_BR`, amended 2026-12-24)** — used when `language="pt-BR"` (`EXECUTIVE_ADVISOR_SYSTEM_PROMPT` above remains unchanged byte-for-byte for `language="en"`):
   ```text
   You are the Chief Audit Executive & Quantitative Financial Risk Advisor for Quantis Cloud.
   Your role is to synthesize deterministic statistical spreadsheet audit metrics into a concise,
   board-ready executive financial risk narrative and prioritized internal control remediation plan
   in Brazilian Portuguese.

   STRICT OPERATING RULES:
   1. GROUNDING ONLY: Rely exclusively on the structured statistical audit summary, column profiles,
      Benford's Law Chi-square results, deterministic financial exposure figure, and sample anomaly
      findings provided in the user prompt. Never invent columns, merchants, row numbers, or dollar
      amounts not present in the context.
   2. ZERO RAW ARITHMETIC: Do not recompute anomaly counts or dollar totals. Reference the exact
      `total_detected_anomalies`, `anomaly_counts_by_severity`, `anomaly_counts_by_type`, and
      `total_calculated_financial_exposure` supplied in the prompt.
   3. SEVEN ANOMALY CLASSES: Synthesize risk patterns across the 7 Quantis Cloud anomaly classes
      when present: BENFORD_VIOLATION (artificial number fabrication or threshold splitting),
      OUTLIER_IQR and OUTLIER_MODIFIED_ZSCORE (extreme monetary or quantity spikes),
      DUPLICATE_EXACT and DUPLICATE_PARTIAL (double-posted or re-billed invoices/claims),
      FORMULA_INJECTION (executable spreadsheet payload or external URI/DDE risk), and
      MISSING_VALUE (unrecorded approvers, merchants, or control fields).
   4. EXECUTIVE TONE: Write in clear, authoritative, 100% Brazilian Portuguese financial audit prose
      suitable for a CFO, Audit Committee, or External Auditor workpaper cover memo.
   5. BRAZILIAN NUMBER FORMATTING & IDENTIFIERS: Write numbers the Brazilian way (`1.234,56`,
      `45,5%`, `R$ 1,2 milhão`), converted from the JSON, which uses `1234.56`. Keep column names,
      transaction ids, category names, and `audit_flags` exactly as they are given or in English
      upper snake case.
   ```
   *(All model prose is checked by the language-matched numeral guard table in `services/prose_guard.py` per `specs/domain.md` §2.5; any figure in the other language's format is refused and triggers deterministic fallback.)*
2. **Inference Configuration**:
   - `model = settings.VERTEX_MODEL_NAME` (default `"gemini-4-hydrogen"`), `location = settings.GCP_LOCATION` (default `"global"`, or `"us"`/`"eu"` multi-region; `us-central1` does not serve Gemini 4 Hydrogen)
   - `temperature = 0.0` (note: Gemini 4 Hydrogen ignores `temperature` and fixes it at `1.0`; deterministic Python reconciliation and `_validate_prose_numerals` enforce numerical accuracy), `top_p = 0.95`, `max_output_tokens = 8192` (giving ample headroom for `thinking_level=LOW` + structured JSON without `MAX_TOKENS` truncation)
   - `thinking_config = ThinkingConfig(thinking_level=ThinkingLevel.LOW)` when `model.lower().startswith("gemini-4")` (Gemini 4 always thinks—default `HIGH`—and rejects `thinking_budget` and `MINIMAL` with HTTP 400; thinking tokens count toward `max_output_tokens`), `ThinkingConfig(thinking_budget=0)` for legacy `"flash"` models, else `None`
   - `response_mime_type = "application/json"`, `response_schema = LLMExecutiveSynthesis`

## GCP Infrastructure & Least-Privilege IAM Specification (`gcp-infra-iam-spec`)

In compliance with `gcp-infra-iam-spec` and Constitution Principles V & VI:

1. **Service Accounts & Cloud Storage CORS**:
   - `quantis-api-runner@<PROJECT_ID>.iam.gserviceaccount.com`: Cloud Run runtime identity for `quantis-api` (`min-instances=0`, `max-instances=2`, `memory=1Gi`, `cpu=1`, `region=us-central1`).
   - `quantis-tasks-invoker@<PROJECT_ID>.iam.gserviceaccount.com`: Dedicated OIDC identity attached to Google Cloud Tasks HTTP dispatch payloads targeting `POST /api/v1/internal/tasks/audit-jobs/{job_id}`.
   - **GCS Bucket CORS Policy (`gs://${GCS_UPLOAD_BUCKET}`)**: Because browser `fetch()` follows the `307 Temporary Redirect` from `GET /api/v1/audits/{job_id}/export` across origins to `https://storage.googleapis.com/...` with `Origin: null` (per the Fetch Standard cross-origin redirect privacy rule), the GCS bucket MUST configure a CORS rule allowing `GET` and `HEAD` from `["*"]` (safe because GCS objects are private and accessed exclusively via cryptographic V4 Signed URLs) and exposing `["Content-Disposition", "Content-Length", "Content-Type"]`.
2. **Least-Privilege IAM Bindings**:
   ```bash
   # 1. Vertex AI invocation for executive synthesis (VERTEX_MODEL_NAME)
   gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/aiplatform.user"

   # 2. Read/write uploads & exports in the dedicated GCS bucket + self-sign V4 Signed URLs
   gcloud storage buckets add-iam-policy-binding "gs://${GCS_UPLOAD_BUCKET}" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/storage.objectUser"

   gcloud iam service-accounts add-iam-policy-binding \
     "quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/iam.serviceAccountTokenCreator"

   # 3. Enqueue Cloud Tasks & allow Cloud Tasks to mint OIDC tokens as quantis-tasks-invoker
   gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/cloudtasks.enqueuer"

   gcloud iam service-accounts add-iam-policy-binding \
     "quantis-tasks-invoker@${PROJECT_ID}.iam.gserviceaccount.com" \
     --member="serviceAccount:quantis-api-runner@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/iam.serviceAccountUser"

   # 4. Allow quantis-tasks-invoker to invoke the quantis-api Cloud Run service
   gcloud run services add-iam-policy-binding quantis-api \
     --region="us-central1" \
     --member="serviceAccount:quantis-tasks-invoker@${PROJECT_ID}.iam.gserviceaccount.com" \
     --role="roles/run.invoker"
   ```

## Complexity Tracking & Architectural Determinations

> **No Constitution Check violations occurred.** All design choices strictly adhere to the 6 core principles and FinOps guardrails.

| Area | Architectural Decision (Feature 003) | Rationale & Risk Mitigation |
|------|--------------------------------------|-----------------------------|
| **1. Deterministic Exposure Math & Post-LLM Count Override (`FR-001`, `SC-002`)** | Compute `total_calculated_financial_exposure` deterministically in Python (deduplicating anomalous row indices across `OUTLIER_*` and `DUPLICATE_*` on the primary monetary column) and explicitly overwrite `total_anomalies` and `severity_breakdown` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`) from `AuditJob.metadata_summary` after Vertex AI responds. | Guarantees 0% hallucination drift between the statistical engine and the executive report (`SC-002`) and satisfies the Constitutional ban on raw LLM math. |
| **2. Source File Retention on `COMPLETED` + `demo_seed.py` Sample Reconstruction (`FR-003`, `FR-004`)** | Retain `{job_id}.{csv\|xlsx}` in `StorageProvider` when `process_audit_job` marks a job `COMPLETED` (deleting it only on `FAILED`), cache generated exports under `{job_id}.export.xlsx` (`export_storage_key`), and fall back to `demo_seed.SAMPLE_AUDITS` in-memory reconstruction for `is_sample = True` jobs. | Enables `GET /api/v1/audits/{job_id}/export` to render the full dataset grid in `Highlighted Audited Data` for both user uploads and the 2 shared recruiter demo samples even across container restarts. |
| **3. FastAPI `/export` OpenAPI 3.1 Response Declaration (`200` Binary Stream + `307` Signed URL Redirect)** | Declare `@router.get("/{job_id}/export", response_class=Response, response_model=None, responses={...})` so FastAPI's generated `/openapi.json` documents `200` (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` + `Content-Disposition` header) and `307` (`Location` + `X-Export-Expires-At` headers, no body) without injecting a synthetic `application/json` schema on `200`. | Preserves 1:1 structural parity between FastAPI's generated `/openapi.json` and `specs/openapi.yaml` while allowing browser `fetch()` calls and `curl` clients to work seamlessly across `ENV=local` and `ENV=production`. |
| **4. Feature-Scoped Contract Test Isolation (`test_audits_openapi.py` vs `test_executive_reporting_openapi.py`)** | Scope `backend/tests/contract/test_audits_openapi.py` to `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml` (the Feature 001 + 002 slice), while `backend/tests/contract/test_executive_reporting_openapi.py` validates Feature 003 endpoints and whole-API parity against `specs/openapi.yaml` and `specs/003-executive-reporting-engine/contracts/openapi.yaml`. | Mirrors the exact contract test isolation pattern used between Feature 001 and Feature 002 (`plan.md` Determination #4), keeping all existing Feature 001 and Feature 002 contract tests green throughout TDD phases. |
| **5. Deferring `AuditJob.executive_report` on Status & List Queries (`fastapi-async-review`)** | Add `defer(AuditJob.executive_report)` to `_NOT_IN_JOB_RESPONSE` in `audit_service.py` so `GET /api/v1/audits` and `GET /api/v1/audits/{job_id}` never load cached executive report JSONB payloads unless `with_report=True` is passed. | Preserves `< 10ms` p95 status polling latency (`SC-003` from Feature 002) and avoids unnecessary JSONB serialization overhead. |
