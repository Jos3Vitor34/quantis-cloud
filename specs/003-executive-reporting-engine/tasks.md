---
description: "Dependency-ordered TDD task list for Feature 003: Vertex AI Executive Financial Reporting, Highlighted Excel Export & Production Cloud Task Integration"
---

# Tasks: Vertex AI Executive Financial Reporting, Highlighted Excel Export & Production Cloud Task Integration

**Input**: Design documents from `/specs/003-executive-reporting-engine/`  
**Prerequisites**: [plan.md](./plan.md) (required), [spec.md](./spec.md) (required), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/openapi.yaml](./contracts/openapi.yaml), [quickstart.md](./quickstart.md)  
**Tests**: Strict Red-Green-Refactor TDD is MANDATORY per Constitution Principle III and feature specification (`SC-001`–`SC-006`). Within every user story phase, test tasks MUST be authored and verified to fail before implementing application logic.  
**Organization**: Tasks are grouped by phase and user story (`US1`, `US2`, `US3`) to enable independent implementation, testing, and incremental delivery.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (operates on distinct files with no unmet dependencies)
- **[Story]**: Maps the task to a specific user story (`[US1]`, `[US2]`, `[US3]`)
- Every task includes an explicit repository-relative file path and verbatim constraints from `data-model.md` and `contracts/openapi.yaml`

---

## Phase 1: Setup (Shared Infrastructure & Dependencies)

**Purpose**: Install Google Cloud / Vertex AI SDK dependencies (`google-genai`, `google-cloud-storage`, `google-cloud-tasks`, `google-auth`), configure mypy typing overrides, and update `.env.example` with Feature 003 configuration defaults.

- [x] T001 Add Feature 003 Python dependencies (`google-genai>=1.0.0`, `google-cloud-storage>=2.18.0`, `google-cloud-tasks>=2.16.0`, `google-auth>=2.35.0`, and `mypy` module overrides for `google.*` if untyped) in `backend/pyproject.toml` and `backend/uv.lock`
- [x] T002 [P] Add Feature 003 environment variable defaults (`AUDIT_REPORT_RATE_LIMIT_PER_HOUR=10`, `VERTEX_AI_ENABLED=false`, `GCP_PROJECT_ID=`, `GCP_LOCATION=us-central1`, `VERTEX_MODEL_NAME=gemini-2.5-flash`, `VERTEX_TIMEOUT_SECONDS=15.0`, `VERTEX_MAX_RETRIES=3`, `GCS_UPLOAD_BUCKET=`, `GCS_SIGNED_URL_EXPIRE_SECONDS=900`, `CLOUD_TASKS_QUEUE_PATH=`, `CLOUD_TASKS_HANDLER_URL=`, `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL=`, `CLOUD_TASKS_OIDC_AUDIENCE=`, preserving `127.0.0.1` loopback for `DATABASE_URL`) in `.env.example`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core settings, error codes, `AuditJob` model extensions, Alembic migration `0003`, Pydantic v2 schemas, Feature 002 contract test slice isolation, source file lifecycle retention on `COMPLETED`, and frontend TypeScript interfaces that MUST be complete before any user story begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [x] T003 Extend `Settings` with `AUDIT_REPORT_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)`, `VERTEX_AI_ENABLED: bool = False`, `GCP_PROJECT_ID: str = ""`, `GCP_LOCATION: str = "us-central1"`, `VERTEX_MODEL_NAME: str = "gemini-2.5-flash"`, `VERTEX_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0)`, `VERTEX_MAX_RETRIES: int = Field(default=3, ge=1, le=10)`, `GCS_UPLOAD_BUCKET: str = ""`, `GCS_SIGNED_URL_EXPIRE_SECONDS: int = Field(default=900, gt=0, le=3600)`, `CLOUD_TASKS_QUEUE_PATH: str = ""`, `CLOUD_TASKS_HANDLER_URL: str = ""`, `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL: str = ""`, and `CLOUD_TASKS_OIDC_AUDIENCE: str = ""` in `backend/app/core/config.py` (with unit tests in `backend/tests/unit/test_config.py`)
- [x] T004 [P] Extend `ErrorCode` enum with `AUDIT_JOB_NOT_COMPLETED = "AUDIT_JOB_NOT_COMPLETED"` and `AUDIT_REPORT_RATE_LIMITED = "AUDIT_REPORT_RATE_LIMITED"` (matching the exact enum order in `specs/openapi.yaml` `ErrorResponse.error_code`) in `backend/app/core/exceptions.py`, and scope `backend/tests/contract/test_audits_openapi.py` to load `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml` for its Feature 002 operation/schema slice assertions (`FEATURE_002_OPERATIONS`, `FEATURE_002_SCHEMAS`, and asserting `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml` is the exact Feature 001 + 002 subset of `specs/openapi.yaml`) so all existing Feature 001 and Feature 002 contract tests stay 100% green independently across Phases 2–6
- [x] T005 Extend `AuditJob` SQLAlchemy 2.0 model (`audit_jobs` table) with verbatim constraints from `data-model.md` (`executive_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)`; `executive_report_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)`; `export_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True, default=None)`) in `backend/app/models/audit_job.py`
- [x] T006 Create Alembic migration `0003_add_executive_report_and_export_fields` (`revision = "0003_exec_report_export"`, `down_revision = "0002_audit_jobs_anomalies"`) adding and dropping `executive_report` (`JSONB`), `executive_report_generated_at` (`DateTime(timezone=True)`), and `export_storage_key` (`String(length=512)`) on `audit_jobs` in `backend/alembic/versions/0003_add_executive_report_and_export_fields.py` (and update `backend/tests/unit/test_audit_models.py` and `backend/tests/integration/test_migrations.py`)
- [x] T007 [P] Create Pydantic v2 executive reporting schemas (`ExecutiveSeverityBreakdown` with required `CRITICAL: int`, `HIGH: int`, `MEDIUM: int`, `LOW: int`; `ExecutiveKeyPattern` with required `anomaly_type: AnomalyType`, `severity: AnomalySeverity`, `affected_columns: list[str]`, `anomaly_count: int`, `headline: str`, `narrative: str`, `financial_risk_impact: str`; `ExecutiveRemediationAction` with required `priority: Literal["IMMEDIATE", "SHORT_TERM", "MEDIUM_TERM"]`, `control_area: str`, `action: str`; and `ExecutiveReportResponse` with required `job_id: uuid.UUID`, `executive_summary: str`, `total_calculated_financial_exposure: float`, `exposure_currency: str`, `exposure_column: str | None`, `total_anomalies: int`, `severity_breakdown: ExecutiveSeverityBreakdown`, `key_patterns: list[ExecutiveKeyPattern]`, `priority_remediation_actions: list[ExecutiveRemediationAction]`, `model_name: str`, `is_fallback: bool`, `generated_at: datetime`, all with `ConfigDict(extra="forbid", from_attributes=True)` and without extra `Field(...)` min/max constraints so `normalize_schema` matches `specs/openapi.yaml` 1:1) in `backend/app/schemas/audit.py`
- [x] T008 Update `backend/app/services/audit_service.py` to: (1) include `defer(AuditJob.executive_report)` in `_NOT_IN_JOB_RESPONSE` and add `with_report: bool = False` to `get_audit_job_for_user(session, user, job_id, *, with_summary: bool = False, with_report: bool = False)` so status/list/report queries never load `executive_report` JSONB unless requested (`fastapi-async-review`), and (2) retain `job.upload_key` in `StorageProvider` when `process_audit_job` transitions a job to `COMPLETED` (deleting `job.upload_key` only in the `FAILED` / `CancelledError` error paths) so `GET /api/v1/audits/{job_id}/export` can read the source spreadsheet (and update existing unit/integration tests expecting post-completion upload deletion)
- [x] T009 [P] Extend `frontend/src/types/audit.ts` with mirrored TypeScript interfaces (`ExecutiveRemediationPriority`, `ExecutiveSeverityBreakdown`, `ExecutiveKeyPattern`, `ExecutiveRemediationAction`, `ExecutiveReportResponse`) and add `AUDIT_JOB_NOT_COMPLETED` and `AUDIT_REPORT_RATE_LIMITED` to `ErrorCode` in `frontend/src/types/auth.ts` (and user-facing messages in `frontend/src/services/describeError.ts`)

**Checkpoint**: Foundation ready — `AuditJob` model extensions, Alembic migration `0003`, Pydantic v2 schemas, query deferral, source file retention on `COMPLETED`, and TypeScript contracts are in place. User Story phases can now proceed.

---

## Phase 3: User Story 1 - Executive Financial Synthesis Across All 7 Anomaly Classes (Priority: P1) 🎯 MVP

**Goal**: Synthesize board-ready executive financial risk reports across all 7 anomaly classes (`BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`) via `GET /api/v1/audits/{job_id}/executive-report?force=false`, computing `total_calculated_financial_exposure` deterministically in Python, invoking Google Vertex AI (`gemini-2.5-flash`, `temperature=0.0`, Pydantic structured output) with bounded exponential backoff and deterministic fallback (`is_fallback=True`), reconciling 100% of anomaly and severity counts (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`) against `AuditJob.metadata_summary`, caching the report in PostgreSQL (`AuditJob.executive_report`) for idempotent `< 150ms` reads, rate-limiting uncached or `force=true` generations to `10/hr/IP` (`429 AUDIT_REPORT_RATE_LIMITED`), and rendering the `ExecutiveReportPanel` in the React workspace.

**Independent Test**: Request `GET /api/v1/audits/{job_id}/executive-report` for a `COMPLETED` `AuditJob` (including the 2 preloaded demo sample audits); verify `200 OK` returns a valid `ExecutiveReportResponse` whose `total_anomalies` and `severity_breakdown` match `AuditJob.metadata_summary` 1:1, verify repeated `force=false` requests return the cached `generated_at` timestamp without consuming rate-limit quota, verify `?force=true` regenerates the report and enforces `10/hr/IP` (`429 AUDIT_REPORT_RATE_LIMITED` with `Retry-After`), verify `PENDING`/`PROCESSING`/`FAILED` jobs return `409 AUDIT_JOB_NOT_COMPLETED`, and verify cross-tenant access returns `404 AUDIT_JOB_NOT_FOUND`.

### Tests for User Story 1 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T010 [P] [US1] Write contract tests validating `GET /api/v1/audits/{job_id}/executive-report` (`200 OK` conforming to `ExecutiveReportResponse`, `force` boolean query parameter, `401`, `404 AUDIT_JOB_NOT_FOUND`, `409 AUDIT_JOB_NOT_COMPLETED`, `422 VALIDATION_ERROR`, and `429 AUDIT_REPORT_RATE_LIMITED` with `Retry-After` header) against `specs/openapi.yaml` in `backend/tests/contract/test_executive_reporting_openapi.py`
- [x] T011 [P] [US1] Write unit tests for `executive_report_service.py` covering: (1) deterministic `total_calculated_financial_exposure` calculation across `MONETARY_TOKENS` columns (`amount`, `total`, `price`, `cost`, `balance`, `payment`, `usd`, `eur`, `gbp`, `brl`, `revenue`, `expense`, `debit`, `credit`, `net`, `gross`, `fee`, `value`, `claim`) using `_HEADER_TOKEN` word-boundary tokenization and `MONETARY_EXCLUSION_TOKENS` (allowing compound headers like `invoice_amount` and `amount_due`, selecting the first matching numeric column left-to-right, and deduplicating by `row_index` across `OUTLIER_IQR` and `OUTLIER_MODIFIED_ZSCORE` on `exposure_column`), plus currency inference (`USD`, `EUR`, `GBP`, `BRL`), `exposure_column` retention on 0-anomaly clean audits with `total_calculated_financial_exposure == 0.0`, and `0.0` / `exposure_column=None` when no monetary column exists, (2) Vertex AI `genai.Client` invocation (`gemini-2.5-flash`, `temperature=0.0`, `response_schema=LLMExecutiveSynthesis`) with post-inference override of hallucinated `total_anomalies`, `severity_breakdown`, and per-pattern `anomaly_count` from `metadata_summary`, (3) bounded exponential backoff (`VERTEX_MAX_RETRIES=3`, `VERTEX_TIMEOUT_SECONDS=15.0`) on `429`/`503`/timeout errors and graceful fallback to `build_deterministic_fallback_report` (`is_fallback=True`, `model_name="deterministic-fallback-v1"`), and (4) clean-audit attestation when `total_detected_anomalies == 0` in `backend/tests/unit/test_executive_report_service.py`
- [x] T012 [P] [US1] Write integration tests for `GET /api/v1/audits/{job_id}/executive-report` covering: (1) first-time on-demand synthesis and PostgreSQL `AuditJob.executive_report` persistence, (2) idempotent cached `force=false` reads returning identical `generated_at` without consuming rate-limit quota, (3) `?force=true` cache bypass and timestamp update, (4) `10/hr/IP` rate limiting (`429 AUDIT_REPORT_RATE_LIMITED` with `Retry-After`) on uncached and `force=true` calls while cached `force=false` calls succeed, (5) demo user access (read + `force=true`) on the 2 seeded sample audits (`Q3_2026_Accounts_Payable_Ledger.xlsx` and `FY2026_Travel_Expense_Reimbursements.csv`), (6) `404 AUDIT_JOB_NOT_FOUND` on cross-tenant or standard-user sample access, and (7) `409 AUDIT_JOB_NOT_COMPLETED` on `PENDING`, `PROCESSING`, and `FAILED` jobs in `backend/tests/integration/test_reporting_and_export_endpoints.py`

### Implementation for User Story 1 (Green & Refactor Phase)

- [x] T013 [P] [US1] Implement `check_executive_report_rate_limit(request: Request)` helper (`AUDIT_REPORT_RATE_LIMIT_PER_HOUR=10` req/hour/IP, raising `429 AUDIT_REPORT_RATE_LIMITED` with `Retry-After` header only when invoked on cache miss or `force=True`) in `backend/app/core/rate_limit.py` and initialize `app.state.executive_report_rate_limiter` in `backend/app/main.py`
- [x] T014 [US1] Implement `executive_report_service.py` with: (1) `EXECUTIVE_ADVISOR_SYSTEM_PROMPT` and `LLMExecutiveSynthesis` Pydantic schema, (2) deterministic monetary column detection and row-deduplicated `total_calculated_financial_exposure` computation, (3) `VertexAIAdvisor` (`google.genai.Client(vertexai=True, ...)` with `15.0s` timeout and 3-attempt exponential backoff with jitter), (4) `build_deterministic_fallback_report` synthesizing findings across all 7 anomaly classes (`is_fallback=True`, `model_name="deterministic-fallback-v1"`), (5) mandatory post-LLM reconciliation overwriting `total_anomalies`, `severity_breakdown`, and `key_patterns[*].anomaly_count` from `AuditJob.metadata_summary`, and (6) `get_or_generate_executive_report(session, request, user, job_id, *, force: bool = False)` executing off-loop inside `worker_slot()` + `asyncio.to_thread` and caching `job.executive_report` and `job.executive_report_generated_at` in `backend/app/services/executive_report_service.py`
- [x] T015 [US1] Implement `GET /api/v1/audits/{job_id}/executive-report` endpoint (`operation_id="getExecutiveReport"`, `response_model=ExecutiveReportResponse`, query parameter `force: Annotated[bool, Query()] = False`, declaring `401`, `404`, `409`, `422`, and `429` responses matching `specs/openapi.yaml`) in `backend/app/api/v1/endpoints/audits.py`
- [x] T016 [P] [US1] Implement `getExecutiveReport(accessToken: string, jobId: string, options?: { force?: boolean }): Promise<ExecutiveReportResponse>` client function in `frontend/src/services/auditApi.ts`
- [x] T017 [US1] Implement `ExecutiveReportPanel` component displaying `executive_summary`, formatted `total_calculated_financial_exposure` KPI (with `exposure_currency` and `exposure_column` attribution), reconciled `severity_breakdown` badges, `key_patterns` cards across the 7 anomaly classes, `priority_remediation_actions` list (`IMMEDIATE`, `SHORT_TERM`, `MEDIUM_TERM`), model/fallback attribution badge, and on-demand "Regenerate report" (`force=true`) button with loading and error states in `frontend/src/components/ExecutiveReportPanel.tsx`
- [x] T017a [US1] Write Red-phase unit and integration tests for `agy`'s Post-Phase 3 Architectural Rulings (`report_worker_slot()` dedicated `asyncio.Semaphore(2)` decoupled from `audit_service.worker_slot()`, `MAX_OUTPUT_TOKENS = 4096`, and `_validate_prose_numerals` post-inference regex check rejecting hallucinated multi-digit figures not in the ground-truth allow-list by falling back to `build_deterministic_fallback_report`) in `backend/tests/unit/test_executive_report_service.py` and `backend/tests/integration/test_reporting_and_export_endpoints.py`
- [x] T017b [US1] Implement `agy`'s Post-Phase 3 Architectural Rulings (`report_worker_slot()` with `REPORT_WORKER_CONCURRENCY = 2`, `MAX_OUTPUT_TOKENS = 4096`, and `_validate_prose_numerals` ground-truth allow-list validation in `reconcile_synthesis` / `generate_executive_report`) in `backend/app/services/executive_report_service.py`

**Checkpoint**: User Story 1 (MVP executive financial reporting slice) is complete and independently testable — completed audits synthesize, reconcile, cache, and force-regenerate executive reports with FinOps rate limiting and deterministic fallback.

---

## Phase 4: User Story 2 - Highlighted Multi-Sheet Excel Audit Workbook Export (Priority: P2)

**Goal**: Generate and cache a 3-sheet OpenPyXL `.xlsx` audit workpaper (`Executive KPI Dashboard`, `Highlighted Audited Data`, `Anomaly Findings Log`) via `GET /api/v1/audits/{job_id}/export` for any `COMPLETED` `AuditJob` (from `.csv` or `.xlsx` uploads as well as the 2 preloaded demo sample audits), applying conditional severity cell/row fills (`CRITICAL > HIGH > MEDIUM > LOW`), borders, embedded OpenPyXL `Comment` annotations across all 7 anomaly classes, and 100% neutralization of `FORMULA_INJECTION` cells/headers (`'` prefix + `cell.data_type = "s"`).

**Independent Test**: Request `GET /api/v1/audits/{job_id}/export` for `.csv`, `.xlsx`, and preloaded demo sample `COMPLETED` audits; load the returned `.xlsx` bytes with `openpyxl.load_workbook(..., data_only=False)` and verify the 3 worksheet titles (`Executive KPI Dashboard`, `Highlighted Audited Data`, `Anomaly Findings Log`), verify severity fill colors (`#FEE2E2`, `#FFEDD5`, `#FEF9C3`, `#E0F2FE`), borders, and aggregated cell `Comment` notes (including `BENFORD_VIOLATION` comments on row 1 headers), and verify every `FORMULA_INJECTION` payload (`=cmd`, `=HYPERLINK(...)`, `=WEBSERVICE(...)`, `+cmd`, `@SUM(...)`) is stored with `data_type == "s"` and a leading single quote (`'`).

### Tests for User Story 2 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T018 [P] [US2] Write contract tests validating `GET /api/v1/audits/{job_id}/export` (`200 OK` with `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` and `Content-Disposition` attachment header in `ENV=local`, `307 Temporary Redirect` with `Location` and `X-Export-Expires-At` headers in `ENV=production`, `401`, `404 AUDIT_JOB_NOT_FOUND`, `409 AUDIT_JOB_NOT_COMPLETED`, and `422 VALIDATION_ERROR`) against `specs/openapi.yaml` in `backend/tests/contract/test_executive_reporting_openapi.py`
- [x] T019 [P] [US2] Write unit tests for `excel_exporter.py` covering: (1) 3-sheet structure (`Executive KPI Dashboard`, `Highlighted Audited Data`, `Anomaly Findings Log`) for both `.csv` (including `;` and `\t` delimiters) and `.xlsx` source bytes, (2) KPI dashboard tables (`Severity Breakdown`, `Anomalies by Class`, `Benford's Law Analysis`, and `Executive Summary`), (3) conditional severity fills and borders (`CRITICAL` `FEE2E2`/`DC2626`, `HIGH` `FFEDD5`/`EA580C`, `MEDIUM` `FEF9C3`/`CA8A04`, `LOW` `E0F2FE`/`0284C7`) with highest-severity precedence when multiple anomalies hit the same cell/row, (4) aggregated OpenPyXL `Comment` annotations on cell-level, row-level (`DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`), and header-level (`BENFORD_VIOLATION`) findings, (5) 100% `FORMULA_INJECTION` neutralization (`'=cmd`, `'=HYPERLINK(...)`, `'=WEBSERVICE(...)`, `'+cmd`, `'@SUM(...)`) with `cell.data_type == "s"` in both `Highlighted Audited Data` and `Anomaly Findings Log` while preserving benign `.xlsx` scalar values and GAAP/IFRS signed numbers (`-125.50`), and (6) frozen header panes (`A2`) and auto-filter on `Anomaly Findings Log` in `backend/tests/unit/test_excel_exporter.py`
- [x] T020 [P] [US2] Write integration tests for `GET /api/v1/audits/{job_id}/export` covering: (1) `200 OK` `.xlsx` binary download and `AuditJob.export_storage_key` caching on `.csv` and `.xlsx` uploads, (2) demo user export of both seeded sample audits (`Q3_2026_Accounts_Payable_Ledger.xlsx` and `FY2026_Travel_Expense_Reimbursements.csv`) even when `/tmp/uploads` is empty (reconstructing source bytes via `demo_seed.SAMPLE_AUDITS`), (3) `404 AUDIT_JOB_NOT_FOUND` on cross-tenant access, and (4) `409 AUDIT_JOB_NOT_COMPLETED` on `PENDING`, `PROCESSING`, and `FAILED` jobs in `backend/tests/integration/test_reporting_and_export_endpoints.py`

### Implementation for User Story 2 (Green & Refactor Phase)

- [x] T021 [US2] Implement 3-sheet OpenPyXL workbook builder (`build_highlighted_audit_workbook`: builds `Executive KPI Dashboard`, `Highlighted Audited Data` with severity fills/borders/comments and strict `'=cmd` + `data_type="s"` formula neutralization, and `Anomaly Findings Log`, plus `sanitize_export_filename(filename)` returning `<sanitized_stem>_audit_report.xlsx`) and `export_audit_workbook_for_user` service method (resolving source bytes from `StorageProvider` or `demo_seed.SAMPLE_AUDITS` for `is_sample=True`, running OpenPyXL inside `worker_slot()` + `asyncio.to_thread`, and caching under `export_key(job.id)` / `job.export_storage_key`) in `backend/app/services/excel_exporter.py`
- [x] T022 [US2] Implement `GET /api/v1/audits/{job_id}/export` endpoint (`operation_id="exportAuditWorkbook"`, `response_class=Response`, `response_model=None`, declaring `200` `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` with `Content-Disposition` header, `307` with `Location` and `X-Export-Expires-At` headers, `401`, `404`, `409`, and `422` responses matching `specs/openapi.yaml`) in `backend/app/api/v1/endpoints/audits.py`
- [x] T023 [P] [US2] Implement `downloadAuditExport(accessToken: string, jobId: string, fallbackFilename: string): Promise<void>` client function (handling both `200 OK` binary blob download and `307`/Signed URL download) in `frontend/src/services/auditApi.ts`
- [x] T024 [US2] Integrate `ExecutiveReportPanel` and the "Download Highlighted Excel (.xlsx)" action button (with busy/error states) into `ReportView` for `COMPLETED` audits in `frontend/src/pages/WorkspacePage.tsx`
- [x] T025 [US2] Extend frontend Vitest suite to verify `ExecutiveReportPanel` rendering, on-demand `?force=true` regeneration, and "Download Highlighted Excel (.xlsx)" invocation and error handling in `frontend/tests/WorkspaceAuditFlow.test.tsx`

**Checkpoint**: User Stories 1 AND 2 are complete — users can view/regenerate AI-reconciled executive financial reports and download multi-sheet highlighted `.xlsx` audit workpapers from the React workspace.

---

## Phase 5: User Story 3 - Production Asynchronous Orchestration via Cloud Tasks & GCS Signed URLs v4 (Priority: P3)

**Goal**: Complete the production cloud storage and asynchronous worker adapters (`GCSStorageProvider` with 15-minute `900s` V4 Signed URLs on `GET /api/v1/audits/{job_id}/export`, `TaskDispatcher` with `LocalTaskDispatcher` and `CloudTasksDispatcher`, and the OIDC-authenticated internal worker endpoint `POST /api/v1/internal/tasks/audit-jobs/{job_id}`) while keeping `ENV=local` 100% self-contained.

**Independent Test**: Verify `GCSStorageProvider` saves/reads/deletes objects and generates 15-minute (`900s`) V4 `GET` Signed URLs resulting in `307 Temporary Redirect` (`Location` + `X-Export-Expires-At`) on `GET /api/v1/audits/{job_id}/export` under `ENV=production`; verify `CloudTasksDispatcher` enqueues an OIDC HTTP task targeting `/api/v1/internal/tasks/audit-jobs/{job_id}`; verify `POST /api/v1/internal/tasks/audit-jobs/{job_id}` rejects missing/invalid/wrong-email OIDC tokens with `401 AUTH_TOKEN_INVALID` and executes `process_audit_job(job_id)` idempotently (`200 OK` `MessageResponse`) when presented with a valid OIDC token.

### Tests for User Story 3 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T026 [P] [US3] Write contract tests validating `POST /api/v1/internal/tasks/audit-jobs/{job_id}` (`operationId: executeAuditJobTask`, `200 OK` conforming to `MessageResponse`, `401 AUTH_TOKEN_INVALID`, `422 VALIDATION_ERROR`) and whole-API parity against `specs/openapi.yaml` and `specs/003-executive-reporting-engine/contracts/openapi.yaml` in `backend/tests/contract/test_executive_reporting_openapi.py`
- [x] T027 [P] [US3] Write unit tests for `storage_service.py` and `task_dispatcher.py` covering: (1) `export_key(job_id)` (`{uuid}.export.xlsx`) validation in `_KEY_PATTERN`, (2) `LocalStorageProvider.signed_download_url` returning `None`, (3) `GCSStorageProvider` (`save`, `read`, `delete`, and `signed_download_url` generating a 15-minute `900s` V4 `GET` Signed URL with `response_disposition` attachment filename and UTC `expires_at`), (4) `LocalTaskDispatcher` delegating to `BackgroundTasks.add_task(process_audit_job, job_id)` vs. `CloudTasksDispatcher` creating an OIDC-signed HTTP `POST` task targeting `{CLOUD_TASKS_HANDLER_URL}/api/v1/internal/tasks/audit-jobs/{job_id}`, and (5) `verify_cloud_tasks_oidc_token` validating Bearer token presence, `google.oauth2.id_token.verify_oauth2_token` audience, `email_verified`, and `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL` match (raising `401 AUTH_TOKEN_INVALID` on any failure) in `backend/tests/unit/test_cloud_tasks_and_gcs.py`
- [x] T028 [P] [US3] Write integration tests verifying: (1) `GET /api/v1/audits/{job_id}/export` returning `307 Temporary Redirect` with `Location` (GCS Signed URL v4) and `X-Export-Expires-At` (15 minutes from now) when `StorageProvider.signed_download_url` returns a signed URL, (2) `POST /api/v1/audits` dispatching via `TaskDispatcher`, and (3) `POST /api/v1/internal/tasks/audit-jobs/{job_id}` rejecting unauthenticated/forged Bearer tokens with `401 AUTH_TOKEN_INVALID` and processing a `PENDING` job to `COMPLETED` (`200 OK` `MessageResponse`) when OIDC verification succeeds in `backend/tests/integration/test_reporting_and_export_endpoints.py`

### Implementation for User Story 3 (Green & Refactor Phase)

- [x] T029 [P] [US3] Extend `backend/app/services/storage_service.py` with `export_key(job_id: uuid.UUID) -> str` (`f"{job_id}.export.xlsx"`), updated `_KEY_PATTERN` (`rf"{_UUID}\.(csv|xlsx|export\.xlsx)"`), `signed_download_url(self, key: str, *, download_filename: str, expires_seconds: int = 900) -> tuple[str, datetime] | None` on `StorageProvider` (`None` on `LocalStorageProvider`), and concrete `GCSStorageProvider` implementation using `google.cloud.storage` (`save`, `read`, `delete`, and V4 `generate_signed_url` wrapped in `asyncio.to_thread`)
- [x] T030 [US3] Implement `TaskDispatcher` protocol (`LocalTaskDispatcher` using FastAPI `BackgroundTasks` and `CloudTasksDispatcher` using `google.cloud.tasks_v2.CloudTasksClient` with `OidcToken` in `asyncio.to_thread`), `get_task_dispatcher(settings: Settings)`, and `verify_cloud_tasks_oidc_token` dependency (`google.oauth2.id_token.verify_oauth2_token` verifying audience, issuer, `email_verified`, and `settings.CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL`, raising `401 AUTH_TOKEN_INVALID` on failure) in `backend/app/services/task_dispatcher.py`
- [x] T031 [US3] Implement `POST /api/v1/internal/tasks/audit-jobs/{job_id}` endpoint (`operation_id="executeAuditJobTask"`, `tags=["tasks"]`, `response_model=MessageResponse`, guarded by `verify_cloud_tasks_oidc_token`, invoking `await audit_service.process_audit_job(job_id)`) in `backend/app/api/v1/endpoints/tasks.py`, mount `tasks.router` in `backend/app/api/v1/router.py`, wire `TaskDispatcher` in `POST /api/v1/audits` (`backend/app/api/v1/endpoints/audits.py`), and update `GET /api/v1/audits/{job_id}/export` (`export_audit_workbook` / `export_audit_workbook_for_user`) so that when `storage.signed_download_url(key, download_filename=filename, expires_seconds=settings.GCS_SIGNED_URL_EXPIRE_SECONDS)` returns `(signed_url, expires_at)`, it returns `307 Temporary Redirect` with `Location: <signed_url>` and `X-Export-Expires-At: <expires_at ISO-8601 UTC>` without reading the cached `.xlsx` bytes back into memory when already cached in GCS
- [x] T031a [US1] Write Red-phase unit tests in `backend/tests/unit/test_executive_report_service.py` for `_validate_prose_numerals` & `ground_truth_figures` hardening: (1) standard Benford expected digit percentages (`30.1`, `17.6`, `12.5`, `9.7`, `7.9`, `6.7`, `5.8`, `5.1`, `4.6`), (2) common remediation timeframe numbers (`14`, `24`, `30`, `48`, `60`, `72`, `90`), (3) written-precision matching (`decimals <= 1` checked within half a step `0.5 * 10**-decimals` vs. `decimals >= 2` checked within `0.01` cent tolerance so `1,234.60` is rejected for `1,234.5678`) plus derived anomaly-class/severity share percentages (`count / total_detected_anomalies * 100`), (4) exact token matching (`_SOURCE_NUMERAL_PATTERN.findall(name)`) instead of substring `in name` for filename/sheet/header exemptions (so `Q3_2026_...` exempts `3` and `2026`, never `20`, `26`, or `202`), and (5) rejecting hallucinated magnitude-suffixed numbers (`$1.2M`, `143K`, `2.5B`, `$1.2MM`, `$3bn`, `$0M`) and hyphenated numeric ranges/compounds (`50-100`, `1000-2000`, `5,555-row`)
- [x] T031b [US1] Implement `_validate_prose_numerals` & `ground_truth_figures` hardening in `backend/app/services/executive_report_service.py` so valid LLM narratives containing standard Benford shares, remediation horizons, written-precision 1-decimal or whole-number rounded metrics (`decimals <= 1` within half a step, `decimals >= 2` within `0.01`), or derived class/severity percentages pass validation while substring leaks, magnitude suffixes (`K`/`M`/`B`/`MM`/`MN`/`BN`), glued ISO currency codes (`USD777,000`), and hyphenated number ranges/compounds are strictly checked

**Checkpoint**: All 3 user stories (`US1`, `US2`, `US3`) are complete and independently verified across local and production cloud adapters.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Enforce Constitution Principles I, II, III, V, and VI quality gates across the full stack and verify end-to-end compliance with `quickstart.md`, `specs/domain.md`, and `specs/openapi.yaml`.

- [x] T032 [P] Verify 100% OpenAPI 3.1 schema parity across FastAPI generated `/openapi.json`, `specs/003-executive-reporting-engine/contracts/openapi.yaml` (byte-identical to `specs/openapi.yaml`), `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml`, and `specs/001-auth-and-demo-session/contracts/openapi.yaml` across `backend/tests/contract/test_auth_openapi.py`, `backend/tests/contract/test_audits_openapi.py`, and `backend/tests/contract/test_executive_reporting_openapi.py`
- [x] T033 [P] Execute backend static analysis and formatting gates (`ruff check .`, `ruff format --check .`, `mypy app tests`) and resolve any findings across `backend/app/` and `backend/tests/`
- [x] T034 [P] Execute frontend static analysis and test gates (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`) and resolve any findings across `frontend/src/` and `frontend/tests/`
- [x] T035 Execute full `pytest` suite (`unit`, `contract`, `integration`), verify loopback standard compliance (`http://localhost:8000` in prose/quickstart vs. `127.0.0.1` in tests/runtime configs per `FR-008`), and validate all end-to-end scenarios documented in `specs/003-executive-reporting-engine/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

```mermaid
flowchart TD
    P1["Phase 1: Setup (T001–T002)"] --> P2["Phase 2: Foundational (T003–T009)"]
    P2 --> US1["Phase 3: US1 - Vertex AI Executive Synthesis (P1 MVP) (T010–T017)"]
    P2 --> US2["Phase 4: US2 - Highlighted Multi-Sheet Excel Export (P2) (T018–T025)"]
    P2 --> US3["Phase 5: US3 - Cloud Tasks OIDC & GCS Signed URLs v4 (P3) (T026–T031)"]
    US1 --> US2
    US2 --> P6["Phase 6: Polish & Verification (T032–T035)"]
    US3 --> P6
```

### User Story Dependencies

- **User Story 1 (P1 — Executive Financial Synthesis Across All 7 Anomaly Classes)**: Depends only on **Phase 2 (Foundational)**. Delivers the standalone `GET /api/v1/audits/{job_id}/executive-report` endpoint, deterministic exposure math, Vertex AI Gemini 2.5 Flash structured output + fallback, 1:1 count reconciliation, PostgreSQL JSONB caching, `10/hr/IP` rate limiting, and `ExecutiveReportPanel.tsx`.
- **User Story 2 (P2 — Highlighted Multi-Sheet Excel Audit Workbook Export)**: Core OpenPyXL engine (`excel_exporter.py`, `T019`, `T021`) depends on **Phase 2** (and optionally incorporates cached `ExecutiveReport` on Tab 1 `Executive KPI Dashboard` when present); workspace integration (`T024`–`T025`) combines `ExecutiveReportPanel` and the Excel export download button in `WorkspacePage.tsx`.
- **User Story 3 (P3 — Production Asynchronous Orchestration via Cloud Tasks & GCS Signed URLs v4)**: `GCSStorageProvider` (`T029`) and `TaskDispatcher` + `/internal/tasks/audit-jobs/{job_id}` (`T030`–`T031`) can be developed after **Phase 2** and plug directly into `GET /api/v1/audits/{job_id}/export` (`307` redirect) and `POST /api/v1/audits`.

### Parallel Opportunities

- **Phase 1 (Setup)**: `T001` (`pyproject.toml`) and `T002` (`.env.example`) operate on independent files and can run in parallel.
- **Phase 2 (Foundational)**: `T004` (`exceptions.py` + `test_audits_openapi.py`), `T007` (`schemas/audit.py`), and `T009` (`frontend/src/types/audit.ts`) operate on independent files and can run in parallel alongside `T003` and `T005`–`T006`.
- **Phase 3 (US1)**: Red-phase tests `T010`, `T011`, and `T012` can be authored in parallel; `T013` (`rate_limit.py`) and `T016` (`auditApi.ts`) can run in parallel.
- **Phase 4 (US2)**: Red-phase tests `T018`, `T019`, and `T020` can be authored in parallel; `T021` (`excel_exporter.py`) and `T023` (`auditApi.ts`) can run in parallel.
- **Phase 5 (US3)**: Red-phase tests `T026`, `T027`, and `T028` can be authored in parallel; `T029` (`storage_service.py`) and `T030` (`task_dispatcher.py`) operate on separate files and can run in parallel.

---

## Parallel Example: User Story 1 & User Story 2

```bash
# Launch all Red-Phase tests for User Story 1 in parallel:
Task: "T010 [P] [US1] Write contract tests validating GET /api/v1/audits/{job_id}/executive-report in backend/tests/contract/test_executive_reporting_openapi.py"
Task: "T011 [P] [US1] Write unit tests for executive_report_service.py in backend/tests/unit/test_executive_report_service.py"
Task: "T012 [P] [US1] Write integration tests for GET /api/v1/audits/{job_id}/executive-report in backend/tests/integration/test_reporting_and_export_endpoints.py"

# Launch independent backend and frontend tasks for User Story 2 in parallel:
Task: "T021 [US2] Implement 3-sheet OpenPyXL workbook builder in backend/app/services/excel_exporter.py"
Task: "T023 [P] [US2] Implement downloadAuditExport client function in frontend/src/services/auditApi.ts"
```

---

## Implementation Strategy

### MVP First (User Story 1 — Executive Financial Synthesis)

1. Complete **Phase 1: Setup** (`T001`–`T002`) and **Phase 2: Foundational** (`T003`–`T009`).
2. Complete **Phase 3: User Story 1** (`T010`–`T017`) following strict Red-Green-Refactor TDD and verify deterministic financial exposure math, 1:1 count reconciliation against `metadata_summary`, idempotent JSONB caching, `force=true` regeneration, and `10/hr/IP` rate limiting.
3. **STOP and VALIDATE**: Verify User Story 1 independently via `pytest` and Quickstart Scenario 1.

### Incremental Delivery

1. Complete **Phase 4: User Story 2** (`T018`–`T025`) to deliver the 3-sheet OpenPyXL highlighted Excel export (`Executive KPI Dashboard`, `Highlighted Audited Data`, `Anomaly Findings Log`) with 100% `'=cmd` formula injection neutralization and full React workspace integration.
2. Complete **Phase 5: User Story 3** (`T026`–`T031`) to activate `GCSStorageProvider` 15-minute V4 Signed URLs (`307 Temporary Redirect`) and `CloudTasksDispatcher` + OIDC-authenticated worker execution (`POST /api/v1/internal/tasks/audit-jobs/{job_id}`).
3. Complete **Phase 6: Polish & Cross-Cutting Concerns** (`T032`–`T035`) to verify 100% OpenAPI 3.1 parity and static analysis gates across backend and frontend.
