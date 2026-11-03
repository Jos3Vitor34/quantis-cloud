---
description: "Dependency-ordered TDD task list for Feature 002: Spreadsheet Ingestion & Statistical Auditing Engine"
---

# Tasks: Spreadsheet Ingestion & Statistical Auditing Engine

**Input**: Design documents from `/specs/002-spreadsheet-audit-engine/`  
**Prerequisites**: [plan.md](./plan.md) (required), [spec.md](./spec.md) (required), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/openapi.yaml](./contracts/openapi.yaml), [quickstart.md](./quickstart.md)  
**Tests**: Strict Red-Green-Refactor TDD is MANDATORY per Constitution Principle III and feature specification (`SC-004`, `SC-005`, `SC-006`). Within every user story phase, test tasks MUST be authored and verified to fail before implementing application logic.  
**Organization**: Tasks are grouped by phase and user story (`US1`, `US2`, `US3`) to enable independent implementation, testing, and incremental delivery.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (operates on distinct files with no unmet dependencies)
- **[Story]**: Maps the task to a specific user story (`[US1]`, `[US2]`, `[US3]`)
- Every task includes an explicit repository-relative file path and verbatim constraints from `data-model.md` and `contracts/openapi.yaml`

---

## Phase 1: Setup (Shared Infrastructure & Dependencies)

**Purpose**: Install analytical engine and multipart form dependencies, configure environment upload guardrails, and add a deterministic reference dataset with seeded financial anomalies.

- [x] T001 Add Feature 002 Python dependencies (`python-multipart>=0.0.22`, `pandas>=2.2,<3`, `numpy>=2.1,<3`, `openpyxl>=3.1.5,<4`, and `pandas-stubs` / `mypy` overrides for untyped `openpyxl` imports) in `backend/pyproject.toml` and `backend/uv.lock`
- [x] T002 [P] Add spreadsheet ingestion and worker configuration defaults (`LOCAL_UPLOAD_DIR=/tmp/uploads`, `MAX_UPLOAD_BYTES_STANDARD=26214400`, `MAX_UPLOAD_BYTES_DEMO=5242880`, `MAX_ROWS_STANDARD=100000`, `MAX_ROWS_DEMO=25000`, `MAX_XLSX_UNCOMPRESSED_BYTES=262144000`, `MAX_PERSISTED_ANOMALIES_PER_JOB=1000`, `AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR=20`, `AUDIT_WORKER_CONCURRENCY=2`) in `.env.example`
- [x] T003 [P] Create deterministic reference financial dataset containing seeded Benford's Law first-digit violations, Tukey IQR and Modified Z-Score outliers, exact and partial duplicate rows, missing values, and a formula injection string in `sample_data/demo_ledger_anomalies.csv`
- [x] T004 [P] Configure `/tmp/uploads` writable directory for local container spreadsheet ingestion in `docker-compose.yml` and `backend/Dockerfile`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core settings, error codes, `AuditJob` and `Anomaly` SQLAlchemy 2.0 models, Alembic migration `0002`, Pydantic v2 schemas, environment-abstracted file storage provider, and frontend TypeScript types that MUST be complete before any user story begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [x] T005 Extend `Settings` with `LOCAL_UPLOAD_DIR` (defaulting to `/tmp/uploads` or OS temp dir), `MAX_UPLOAD_BYTES_STANDARD=26214400` (`25 MB`), `MAX_UPLOAD_BYTES_DEMO=5242880` (`5 MB`), `MAX_ROWS_STANDARD=100000`, `MAX_ROWS_DEMO=25000`, `MAX_XLSX_UNCOMPRESSED_BYTES=262144000` (`250 MiB`), `MAX_PERSISTED_ANOMALIES_PER_JOB=1000`, `AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR=20`, and `AUDIT_WORKER_CONCURRENCY=2` in `backend/app/core/config.py` (and sync `MAX_XLSX_UNCOMPRESSED_BYTES=262144000` and `MAX_PERSISTED_ANOMALIES_PER_JOB=1000` into `.env.example`)
- [x] T006 [P] Extend `ErrorCode` enum with `AUDIT_FILE_TOO_LARGE`, `AUDIT_FILE_INVALID`, `AUDIT_JOB_NOT_FOUND`, and `AUDIT_RATE_LIMITED` in `backend/app/core/exceptions.py`, and scope `backend/tests/contract/test_auth_openapi.py` to the Feature 001 `/api/v1/auth/*` contract slice (`AUTH_PATHS`, auth component schemas, and asserting `specs/001-auth-and-demo-session/contracts/openapi.yaml` is the exact `/api/v1/auth/*` subset of `specs/openapi.yaml`) so all 51 Feature 001 Auth contract tests stay 100% green independently across Phases 2–5
- [x] T007 Create `AuditJob` SQLAlchemy 2.0 model (`audit_jobs` table) with verbatim constraints (`id: UUID, Nullable: NO, Default: uuid4(), Primary Key (pk_audit_jobs)`; `user_id: UUID, Nullable: YES, Default: NULL, Foreign Key (users.id, ON DELETE CASCADE), INDEX (ix_audit_jobs_user_id)`; `is_sample: BOOLEAN, Nullable: NO, Default: false, INDEX (ix_audit_jobs_is_sample)`; `filename: VARCHAR(255), Nullable: NO`; `file_format: VARCHAR(16), Nullable: NO, Enum: CSV, XLSX`; `file_size_bytes: BIGINT, Nullable: NO, > 0`; `status: VARCHAR(32), Nullable: NO, Default: 'PENDING', Enum: PENDING, PROCESSING, COMPLETED, FAILED, INDEX (ix_audit_jobs_status)`; `row_count: INTEGER, Nullable: YES, Default: NULL`; `column_count: INTEGER, Nullable: YES, Default: NULL`; `anomaly_count: INTEGER, Nullable: NO, Default: 0`; `metadata_summary: JSONB, Nullable: YES, Default: NULL`; `error_message: TEXT, Nullable: YES, Default: NULL`; `created_at: TIMESTAMPTZ, Nullable: NO, Default: now() UTC`; `updated_at: TIMESTAMPTZ, Nullable: NO, Default: now() UTC`; `completed_at: TIMESTAMPTZ, Nullable: YES, Default: NULL`; composite index `ix_audit_jobs_user_created_at` on `(user_id, created_at DESC)`) in `backend/app/models/audit_job.py`
- [x] T008 Create `Anomaly` SQLAlchemy 2.0 model (`anomalies` table) with verbatim constraints (`id: UUID, Nullable: NO, Default: uuid4(), Primary Key (pk_anomalies)`; `audit_job_id: UUID, Nullable: NO, Foreign Key (audit_jobs.id, ON DELETE CASCADE), INDEX (ix_anomalies_audit_job_id)`; `anomaly_type: VARCHAR(32), Nullable: NO, Enum: BENFORD_VIOLATION, OUTLIER_IQR, OUTLIER_MODIFIED_ZSCORE, DUPLICATE_EXACT, DUPLICATE_PARTIAL, FORMULA_INJECTION, MISSING_VALUE`; `severity: VARCHAR(16), Nullable: NO, Enum: LOW, MEDIUM, HIGH, CRITICAL`; `row_index: INTEGER, Nullable: YES, Default: NULL`; `column_name: VARCHAR(255), Nullable: YES, Default: NULL`; `observed_value: TEXT, Nullable: NO, Formula-neutralized`; `expected_or_threshold: TEXT, Nullable: NO`; `details: JSONB, Nullable: YES, Default: NULL`; `created_at: TIMESTAMPTZ, Nullable: NO, Default: now() UTC`; composite index `ix_anomalies_job_type_severity` on `(audit_job_id, anomaly_type, severity)`) in `backend/app/models/anomaly.py` and export `AuditJob` and `Anomaly` in `backend/app/models/__init__.py`
- [x] T009 Create Alembic migration `0002_create_audit_jobs_and_anomalies` with full `upgrade()` and `downgrade()` DDL for `audit_jobs` and `anomalies` tables and indexes in `backend/alembic/versions/0002_create_audit_jobs_and_anomalies.py`
- [x] T010 [P] Create Pydantic v2 audit schemas (`AuditJobResponse`, `AuditJobListResponse`, `ColumnProfile`, `BenfordDigitStat`, `BenfordColumnAnalysis`, `AuditMetadataSummary`, `AnomalyResponse`, `AuditReportResponse`) with `ConfigDict(extra="forbid", from_attributes=True)` matching `specs/openapi.yaml` 1:1 in `backend/app/schemas/audit.py`
- [x] T011 [P] Implement environment-abstracted file storage service (`StorageProvider`: async/thread-safe save, read, and cleanup of uploaded files under `LOCAL_UPLOAD_DIR` in `ENV=local` and GCS bucket hook in `ENV=production`) in `backend/app/services/storage_service.py`
- [x] T012 [P] Create mirrored TypeScript audit interfaces (`AuditFileFormat`, `AuditJobStatus`, `AnomalyType`, `AnomalySeverity`, `AuditJobResponse`, `AuditJobListResponse`, `ColumnProfile`, `BenfordDigitStat`, `BenfordColumnAnalysis`, `AuditMetadataSummary`, `AnomalyResponse`, `AuditReportResponse`) in `frontend/src/types/audit.ts` and add `AUDIT_FILE_TOO_LARGE`, `AUDIT_FILE_INVALID`, `AUDIT_JOB_NOT_FOUND`, and `AUDIT_RATE_LIMITED` to `ErrorCode` in `frontend/src/types/auth.ts`

**Checkpoint**: Foundation ready — `audit_jobs` and `anomalies` models, Alembic migration `0002`, Pydantic v2 schemas, storage service, and TypeScript contracts are in place. User Story phases can now proceed.

---

## Phase 3: User Story 1 - Tiered Spreadsheet Ingestion & Structural Validation (Priority: P1) 🎯 MVP

**Goal**: Allow authenticated standard users (up to `25 MB`) and 1-Click Recruiter Demo users (up to `5 MB`) to upload `.csv` and `.xlsx` datasets via `POST /api/v1/audits` (`multipart/form-data`), synchronously enforcing tiered size limits (`413 AUDIT_FILE_TOO_LARGE`), binary magic-byte and XLSX ZIP decompression bomb checks (`422 AUDIT_FILE_INVALID`), column header sanitization, formula injection (`=`, `+`, `-`, `@`) neutralization, and returning `202 Accepted` with a tracked `AuditJobResponse`.

**Independent Test**: Submit valid and invalid `.csv` and `.xlsx` uploads to `POST /api/v1/audits` using both standard and demo Bearer tokens; verify `202 Accepted` returns a persisted `AuditJobResponse` (`is_sample: false`), verify demo uploads `> 5 MB` and standard uploads `> 25 MB` return `413 AUDIT_FILE_TOO_LARGE`, verify spoofed executables (`MZ`, `\x7fELF`, NUL bytes, corrupted ZIPs) return `422 AUDIT_FILE_INVALID`, and verify untrimmed/duplicate headers and formula triggers (`=`, `+`, `-`, `@`) are deterministically sanitized.

### Tests for User Story 1 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T013 [P] [US1] Write contract tests validating `POST /api/v1/audits` (`202 Accepted` conforming to `AuditJobResponse`, `401`, `413 AUDIT_FILE_TOO_LARGE`, `422 AUDIT_FILE_INVALID`, `429 AUDIT_RATE_LIMITED`) against `specs/openapi.yaml` in `backend/tests/contract/test_audits_openapi.py`
- [x] T014 [P] [US1] Write unit tests for tiered upload size limits (`25 MB` standard vs `5 MB` demo), `.csv` and `.xlsx` binary magic-byte inspection (rejecting `MZ`, `\x7fELF`, `%PDF`, OLE2 `.xls`, NUL bytes, and non-OOXML ZIPs), XLSX decompression bomb protection (`> 250 MiB` uncompressed), header normalization/deduplication (`Unnamed: 0` -> `column_1`, case-preserving `["Amount", "Amount"]` -> `["Amount", "Amount_2"]`, and `'`-prefixed formula headers), and cell formula injection (`=`, `+`, `-`, `@`) neutralization (preserving signed numbers like `-125.50` and `-$1,200.00` as well as isolated `-`/`+` or `-`/`+` followed strictly by whitespace) in `backend/tests/unit/test_file_validator.py`
- [x] T015 [P] [US1] Write integration tests for `POST /api/v1/audits` covering valid `.csv` and `.xlsx` uploads by standard and demo users, `> 5 MB` demo upload rejection (`413`), spoofed binary rejection (`422`), unauthenticated rejection (`401`), and upload rate limiting (`429`) in `backend/tests/integration/test_audit_endpoints.py`

### Implementation for User Story 1 (Green & Refactor Phase)

- [x] T016 [P] [US1] Implement synchronous upload validation (`validate_uploaded_spreadsheet`: streamed `64 KiB` chunked size check against `MAX_UPLOAD_BYTES_STANDARD` / `MAX_UPLOAD_BYTES_DEMO`, `.csv` text/magic-byte check, `.xlsx` `PK\x03\x04` + `zipfile` `[Content_Types].xml`/`xl/worksheets/sheet*.xml` + `250 MiB` uncompressed size check) and header/formula sanitization helpers (`sanitize_headers`, `is_formula_injection`, `neutralize_formula_value`) in `backend/app/services/file_validator.py`
- [x] T017 [P] [US1] Implement `enforce_audit_upload_rate_limit` dependency (`AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR=20` req/hour/IP, raising `429 AUDIT_RATE_LIMITED` with `Retry-After` header) in `backend/app/core/rate_limit.py` and initialize `app.state.audit_upload_rate_limiter` in `backend/app/main.py`
- [x] T018 [US1] Implement `create_audit_job` service method (validates upload via `file_validator`, saves bytes via `storage_service`, inserts `AuditJob` with `user_id=user.id`, `is_sample=False`, `status="PENDING"`, and `key_columns`, and schedules background execution) in `backend/app/services/audit_service.py`
- [x] T019 [US1] Implement `POST /api/v1/audits` endpoint (`operation_id="createAuditJob"`, `status_code=status.HTTP_202_ACCEPTED`, `response_model=AuditJobResponse`, accepting `file: Annotated[UploadFile, File()]` and `key_columns: Annotated[str | None, Form(max_length=1000)] = None`) in `backend/app/api/v1/endpoints/audits.py` and mount `audits.router` in `backend/app/api/v1/router.py`
- [x] T020 [P] [US1] Implement `uploadAuditSpreadsheet(accessToken, file, keyColumns)` API client function using `FormData` (`multipart/form-data`, wrapped with `authorizedRequest` from `AuthContext`) in `frontend/src/services/auditApi.ts`
- [x] T021 [US1] Implement `AuditUploadForm` component featuring `.csv` / `.xlsx` drag-and-drop and file input, tier size badge (`Up to 5 MB in Demo mode` / `Up to 25 MB`), optional `key_columns` field, upload progress state, and accessible error alerts in `frontend/src/components/AuditUploadForm.tsx`
- [x] T022 [US1] Write frontend component tests verifying `AuditUploadForm` submits `FormData` with `file` and optional `key_columns` and renders `413` / `422` validation errors in `frontend/tests/WorkspaceAuditFlow.test.tsx`

### Post-Phase 3 Architectural & Spec Synchronization (Complete Before Phase 4) ⚠️

- [x] T022a [US1] Write Red-phase unit and integration tests for the 4 Post-Phase 3 architectural resolutions: (1) `is_formula_injection` and `neutralize_formula_value` in `backend/tests/unit/test_file_validator.py` must return `False` (and not prefix `'`) for isolated `"-"` or `"+"` cells, `"-"`/`"+"` followed strictly by whitespace (`" - "`, `"-   "`), and whitespace-separated signed numbers (`"- 125"`, `"- 125.50"`), while flagging prefixes (`=`, `+`, `-`, `@`, including after leading `\t`, `\r`, `\n`, or spaces) followed by alphanumeric characters, cell references, or executable expressions (`"=1+1"`, `"+cmd"`, `"-2+3"`, `"--125"`, `"@SUM(A1)"`); (2) `AuditJob.key_columns` (`JSONB` nullable `list[str]`) column presence and migration parity in `backend/tests/unit/test_audit_models.py` and `backend/tests/integration/test_migrations.py`, plus `POST /api/v1/audits` persisting parsed trimmed non-empty `key_columns` (e.g., `" invoice_id , vendor "` -> `["invoice_id", "vendor"]`, or `None` when omitted/blank) on the `AuditJob` row in `backend/tests/integration/test_audit_endpoints.py`; and (3) global `StarletteHTTPException` error handler in `backend/tests/integration/test_audit_endpoints.py` verifying that malformed `multipart/form-data` bodies (`400`), unknown routes (`404`), and unsupported HTTP methods (`405`, preserving `Allow` header) return the canonical `ErrorResponse` JSON envelope (`{"detail": "...", "error_code": "VALIDATION_ERROR"}`)
- [x] T022b [US1] Implement Post-Phase 3 architectural fixes to turn `T022a` Green: (1) update `is_formula_injection` in `backend/app/services/file_validator.py` so isolated `-`/`+`, `-`/`+` followed strictly by whitespace, and signed numbers with optional post-sign whitespace (`- 125.50`) are exempt from formula injection; (2) add `key_columns: Mapped[list[str] | None] = mapped_column(JSONB, default=None)` to `AuditJob` in `backend/app/models/audit_job.py` and `backend/alembic/versions/0002_create_audit_jobs_and_anomalies.py`, parse comma-separated `key_columns` in `audit_service.create_audit_job` (`backend/app/services/audit_service.py`), and pass `key_columns` from `POST /api/v1/audits` (`backend/app/api/v1/endpoints/audits.py`) so background queue execution requires only `job_id`; and (3) register `@app.exception_handler(StarletteHTTPException)` in `backend/app/main.py` returning `ErrorResponse(detail=..., error_code=ErrorCode.VALIDATION_ERROR)` while preserving `exc.headers`

**Checkpoint**: User Story 1 (MVP ingestion slice) and Post-Phase 3 synchronization are complete and independently testable — standard and demo users can securely upload `.csv` and `.xlsx` spreadsheets with full magic-byte, size, formula-injection hardening, and persisted `key_columns`.

---

## Phase 4: User Story 2 - Deterministic Statistical Auditing Engine (Priority: P2)

**Goal**: Execute asynchronous, non-blocking statistical auditing on uploaded spreadsheets to extract column metadata (`ColumnProfile`), run **Benford's Law First-Digit Analysis** (with closed-form exact Chi-square goodness-of-fit at $df = 8, \alpha = 0.05$), detect numeric outliers via **Tukey's IQR** ($Q_1 - 1.5 \times \text{IQR}$, $Q_3 + 1.5 \times \text{IQR}$) and **Modified Z-Score** (MAD $|M_i| > 3.5$ with standard $Z\text{-Score} > 3.0$ fallback), identify **Exact & Partial Duplicate Rows**, and deterministically persist `AuditMetadataSummary` and up to `1,000` `Anomaly` records per job in PostgreSQL.

**Independent Test**: Run `statistical_engine` and background audit execution against `sample_data/demo_ledger_anomalies.csv` and curated `.xlsx` workbooks; verify 100% deterministic reproducibility of Benford $\chi^2$ and $p$-values, IQR bounds, Modified Z-Scores, exact/partial duplicate row indices, formula injection findings, and `AuditJob` transition to `COMPLETED` (or `FAILED` when row limits are exceeded or tables are empty).

### Tests for User Story 2 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T023 [P] [US2] Write unit tests for `statistical_engine.py` covering: (1) `ColumnProfile` inference (`NUMERIC`, `CATEGORICAL`, `DATETIME`, `BOOLEAN`, `EMPTY`) and `MISSING_VALUE` detection, (2) Benford's Law leading digit (`1`–`9`) extraction, closed-form exact $\chi^2$ $p$-value ($df = 8$), $\chi^2 > 15.507313$ `BENFORD_VIOLATION` severity (`MEDIUM` at $p < 0.05$, `HIGH` at $p < 0.01$), and `< 30` positive values `INSUFFICIENT_SAMPLE_SIZE` handling, (3) `OUTLIER_IQR` inner/outer fence detection and zero-IQR safety, (4) `OUTLIER_MODIFIED_ZSCORE` MAD ($|M_i| > 3.5$) and $\text{MAD} = 0$ standard Z-Score ($|Z_i| > 3.0$) fallback, (5) `DUPLICATE_EXACT` and `DUPLICATE_PARTIAL` (both explicit `key_columns` and identifier-token heuristic fallback), (6) `1,000` anomaly deterministic sorting/capping with exact aggregate totals in `AuditMetadataSummary`, and (7) bit-for-bit identical output across repeated runs in `backend/tests/unit/test_statistical_engine.py`
- [x] T024 [P] [US2] Write integration tests verifying end-to-end asynchronous processing from `POST /api/v1/audits` through background completion (`status="COMPLETED"`, populated `row_count`, `column_count`, `anomaly_count`, `metadata_summary`, and `anomalies` rows) as well as graceful `status="FAILED"` handling when a file has zero data rows or exceeds `MAX_ROWS_STANDARD` / `MAX_ROWS_DEMO` in `backend/tests/integration/test_audit_endpoints.py`

### Implementation for User Story 2 (Green & Refactor Phase)

- [x] T025 [P] [US2] Implement tabular DataFrame loader (`.csv` and first visible non-empty `.xlsx` worksheet), `MAX_ROWS_STANDARD`/`MAX_ROWS_DEMO` row limit enforcement, column type inference (`ColumnProfile`), `MISSING_VALUE` detector, and `FORMULA_INJECTION` cell scanner/neutralizer in `backend/app/services/statistical_engine.py`
- [x] T026 [US2] Implement Benford's Law First-Digit Analyzer (`BenfordColumnAnalysis` with exact closed-form $df = 8$ survival function $p = e^{-\chi^2/2}(1 + \chi^2/2 + (\chi^2)^2/8 + (\chi^2)^3/48)$ and $\chi^2_{0.05, 8} = 15.507313$ threshold), Tukey's IQR outlier detector (`OUTLIER_IQR`), and Modified Z-Score outlier detector (`OUTLIER_MODIFIED_ZSCORE` with MAD and $\text{MAD} = 0$ standard Z-Score fallback) in `backend/app/services/statistical_engine.py`
- [x] T027 [US2] Implement Exact Duplicate (`DUPLICATE_EXACT`) and Partial Duplicate (`DUPLICATE_PARTIAL` matching optional `job.key_columns` against raw/sanitized headers first and falling back to deterministic identifier-column heuristic selection when omitted or when no supplied column names match) detectors and the deterministic `1,000`-row anomaly sorting/capping pipeline in `backend/app/services/statistical_engine.py`
- [x] T028 [US2] Implement `process_audit_job(job_id)` background worker in `backend/app/services/audit_service.py` (accepts only `job_id` for a lean, idempotent queue contract; uses an independent `AsyncSession` from `get_session_factory()`, reads `job.key_columns` from PostgreSQL, transitions `PENDING` -> `PROCESSING`, runs `statistical_engine` inside `asyncio.to_thread` guarded by `asyncio.Semaphore(settings.AUDIT_WORKER_CONCURRENCY)`, persists `AuditMetadataSummary` and up to `1,000` `Anomaly` rows, transitions to `COMPLETED` or `FAILED` with user-safe `error_message`, and deletes temporary file via `storage_service`)
- [x] T029 [US2] Wire FastAPI `BackgroundTasks` in `POST /api/v1/audits` (`backend/app/api/v1/endpoints/audits.py`) to dispatch `process_audit_job(job.id)` (passing only `job.id`) immediately upon `202 Accepted`

### Post-Phase 4 Architectural & Spec Synchronization (Complete Before Phase 5) ⚠️

- [ ] T029a [US2] Write Red-phase unit and integration tests for the 6 Post-Phase 4 architectural rulings in `backend/tests/unit/test_statistical_engine.py`, `backend/tests/unit/test_config.py`, and `backend/tests/integration/test_audit_endpoints.py`: (1) Tiered maximum column count enforcement (`MAX_COLUMNS_STANDARD=100`, `MAX_COLUMNS_DEMO=50` in `Settings` with `MAX_COLUMNS_DEMO <= MAX_COLUMNS_STANDARD` validator; `audit_spreadsheet(..., max_columns=...)` raising `SpreadsheetAuditError` with `"Spreadsheet exceeds the maximum allowed column limit of {max_columns:,} columns for standard accounts."` / `"demo sessions."` and background jobs transitioning to `FAILED` when exceeded, aborting immediately during `_collect` before row padding/profiling); (2) Temporal/date exclusion from inferred partial-duplicate keys (`TEMPORAL_TOKENS = {"date", "time", "dt", "created", "updated", "timestamp", "posted", "due", "period", "year", "month", "day"}` and `DATETIME`/`BOOLEAN`/`EMPTY` columns excluded from `_resolve_key_columns` heuristic so `invoice_date` is excluded, re-billed invoices on different dates trigger `DUPLICATE_PARTIAL`, and `sample_data/demo_ledger_anomalies.csv` infers `key_columns_used == ["invoice_id", "vendor_code"]`); (3) Benford's Law eligibility hardening (`_benford` marks `eligible=False, status="INSUFFICIENT_SAMPLE_SIZE", chi_square=None, p_value=None, conforms=None` and emits no `BENFORD_VIOLATION` when a numeric column's header tokens intersect `IDENTIFIER_TOKENS` or `TEMPORAL_TOKENS`, or when positive values form an arithmetic sequence); (4) XLSX benign standard formula vs. dangerous formula injection distinction (standard `.xlsx` formulas like `=SUM(A1:A2)` or `=A2*B2` are not flagged as `FORMULA_INJECTION` and use cached `data_only=True` scalar values when present, whereas dangerous `.xlsx` formulas containing DDE `|`/`!`, `cmd`/`powershell`, `WEBSERVICE`, `FILTERXML`, `HYPERLINK`, `CALL`, `REGISTER.ID`, `RTD`, `EXEC`, `SYSTEM`, `SHELL`, or external URIs/workbook paths `[` / `http://` / `\\` are flagged as `CRITICAL` `FORMULA_INJECTION`, and all `.csv` formula strings including `=SUM(...)` remain `CRITICAL` `FORMULA_INJECTION`); (5) `AUDIT_WORKER_CONCURRENCY` default updated to `1` in `Settings` and `.env.example` to keep `512 MiB` Cloud Run instances within memory budget; and (6) CSV delimiter auto-detection via `csv.Sniffer().sniff(text[:4096], delimiters=",;\t")` supporting `,`, `;`, and `\t` (with deterministic fallback to `,` on `csv.Error`)
- [ ] T029b [US2] Implement the 6 Post-Phase 4 architectural fixes to turn `T029a` Green across `backend/app/core/config.py`, `.env.example`, `backend/app/services/file_validator.py`, `backend/app/services/statistical_engine.py`, and `backend/app/services/audit_service.py`

**Checkpoint**: User Stories 1 AND 2 (including Post-Phase 4 architectural hardening) are complete — uploaded spreadsheets are automatically parsed and audited in the background with 100% deterministic Benford, IQR, Modified Z-Score, and Duplicate mathematics and strict row/column/memory guardrails.

---

## Phase 5: User Story 3 - Fast Job Polling & Tenant-Isolated Audit Report Retrieval (Priority: P3)

**Goal**: Provide fast job status polling (`GET /api/v1/audits/{job_id}`), tenant-scoped job listing (`GET /api/v1/audits`), full report and filterable/paginated anomaly retrieval (`GET /api/v1/audits/{job_id}/report`), idempotent preloaded sample audits (`is_sample = true`) for 1-Click Recruiter Demo evaluators, and the complete interactive React audit workspace (`WorkspacePage`, `BenfordChart`, `AnomalyTable`).

**Independent Test**: Poll `GET /api/v1/audits/{job_id}` until `COMPLETED`, retrieve `GET /api/v1/audits/{job_id}/report` with `anomaly_type`, `severity`, `limit`, and `offset` filters, verify `GET /api/v1/audits` returns preloaded `is_sample = true` jobs for demo users (`is_demo = true`) and hides them from standard users, verify cross-tenant access attempts return `404 AUDIT_JOB_NOT_FOUND`, and verify the React workspace renders live polling, Benford distributions, and filterable anomaly tables.

### Tests for User Story 3 (Red Phase - Write First & Verify Fail) ⚠️

- [ ] T030 [P] [US3] Write contract tests validating `GET /api/v1/audits` (`200` `AuditJobListResponse`, `401`), `GET /api/v1/audits/{job_id}` (`200` `AuditJobResponse`, `401`, `404`, `422`), and `GET /api/v1/audits/{job_id}/report` (`200` `AuditReportResponse`, `401`, `404`, `422`, including query parameter validation for `anomaly_type`, `severity`, `limit`, `offset`) against `specs/openapi.yaml` in `backend/tests/contract/test_audits_openapi.py`
- [ ] T031 [P] [US3] Write integration tests for `GET /api/v1/audits`, `GET /api/v1/audits/{job_id}`, and `GET /api/v1/audits/{job_id}/report` covering: (1) status polling and full report retrieval, (2) filtering by `anomaly_type` and `severity` and pagination via `limit`/`offset`, (3) strict BOLA/IDOR tenant isolation (`User A` accessing `User B`'s job or a standard user accessing a demo sample job receives `404 AUDIT_JOB_NOT_FOUND`), (4) idempotent preloaded sample audit seeding (`is_sample = true`) for demo sessions, and (5) expired demo session rejection (`401 AUTH_DEMO_SESSION_EXPIRED`) in `backend/tests/integration/test_audit_endpoints.py`

### Implementation for User Story 3 (Green & Refactor Phase)

- [ ] T032 [P] [US3] Implement idempotent preloaded demo sample seeding service (`ensure_demo_sample_audits`: seeds two deterministic UUIDv5 `AuditJob` records with `is_sample=True, user_id=None`—`Q3_2026_Accounts_Payable_Ledger.xlsx` and `FY2026_Travel_Expense_Reimbursements.csv`—and their associated `Anomaly` rows) in `backend/app/services/demo_seed.py`
- [ ] T033 [US3] Implement `list_user_audit_jobs`, `get_audit_job_for_user`, and `get_audit_report_for_user` in `backend/app/services/audit_service.py` (enforcing `audit_job.user_id == user.id` for standard users, `audit_job.user_id == user.id OR audit_job.is_sample == True` for `user.is_demo == True` after ensuring demo sample seed, raising `404 AUDIT_JOB_NOT_FOUND` on unauthorized/missing jobs, and applying `anomaly_type`, `severity`, `limit`, and `offset` queries)
- [ ] T034 [US3] Implement `GET /api/v1/audits` (`operation_id="listAuditJobs"`), `GET /api/v1/audits/{job_id}` (`operation_id="getAuditJobStatus"`), and `GET /api/v1/audits/{job_id}/report` (`operation_id="getAuditJobReport"`) endpoints in `backend/app/api/v1/endpoints/audits.py`
- [ ] T035 [P] [US3] Implement `listAuditJobs`, `getAuditJobStatus`, and `getAuditJobReport` client functions in `frontend/src/services/auditApi.ts`
- [ ] T036 [P] [US3] Implement `BenfordChart` component displaying observed vs. expected first-digit (`1`–`9`) frequency bars, sample size, Chi-square ($\chi^2$) statistic, $p$-value, and conformity status badge in `frontend/src/components/BenfordChart.tsx`
- [ ] T037 [P] [US3] Implement `AnomalyTable` component with `anomaly_type` and `severity` filter selectors, row/column badges, formula-neutralized value display, and pagination controls in `frontend/src/components/AnomalyTable.tsx`
- [ ] T038 [US3] Upgrade `WorkspacePage` to integrate `AuditUploadForm`, audit job list (with `Sample` badge for `is_sample` jobs), automatic status polling while an active job is `PENDING` or `PROCESSING`, dataset metadata & column profile summary cards, `BenfordChart`, and `AnomalyTable` in `frontend/src/pages/WorkspacePage.tsx`
- [ ] T039 [US3] Write frontend component/integration tests verifying demo sample audit loading, live polling transition from `PROCESSING` to `COMPLETED`, Benford chart rendering, and anomaly filtering in `frontend/tests/WorkspaceAuditFlow.test.tsx`

**Checkpoint**: All 3 user stories (`US1`, `US2`, `US3`) are complete and independently verified across backend and frontend.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Enforce Constitution Principles I, II, III, V, and VI quality gates across the full stack and verify end-to-end compliance with `quickstart.md` and `specs/openapi.yaml`.

- [ ] T040 [P] Verify 100% OpenAPI 3.1 schema parity across FastAPI generated `/openapi.json`, `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml` (byte-identical to `specs/openapi.yaml`), and `specs/001-auth-and-demo-session/contracts/openapi.yaml` (verified as the exact `/api/v1/auth/*` subset), supporting both `application/json` and `multipart/form-data` request bodies in `backend/tests/contract/test_auth_openapi.py` and `backend/tests/contract/test_audits_openapi.py`
- [ ] T041 [P] Execute backend static analysis and formatting gates (`ruff check .`, `ruff format --check .`, `mypy app tests`) and resolve any findings across `backend/app/` and `backend/tests/`
- [ ] T042 [P] Execute frontend static analysis and test gates (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`) and resolve any findings across `frontend/src/` and `frontend/tests/`
- [ ] T043 Execute full `pytest` suite (`unit`, `contract`, `integration`) and validate all end-to-end scenarios documented in `specs/002-spreadsheet-audit-engine/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

```mermaid
flowchart TD
    P1["Phase 1: Setup (T001–T004)"] --> P2["Phase 2: Foundational (T005–T012)"]
    P2 --> US1["Phase 3: US1 - Spreadsheet Ingestion & Validation (P1 MVP) (T013–T022)"]
    P2 --> US2["Phase 4: US2 - Deterministic Statistical Engine (P2) (T023–T029)"]
    US1 --> US3["Phase 5: US3 - Polling, Reports & Demo Workspace (P3) (T030–T039)"]
    US2 --> US3
    US3 --> P6["Phase 6: Polish & Verification (T040–T043)"]
```

### User Story Dependencies

- **User Story 1 (P1 — Tiered Spreadsheet Ingestion & Structural Validation)**: Depends only on **Phase 2 (Foundational)**. Delivers the standalone upload endpoint, magic-byte/size/ZIP-bomb hardening, and upload UI.
- **User Story 2 (P2 — Deterministic Statistical Auditing Engine)**: Pure statistical engine (`statistical_engine.py`, `T023`, `T025`–`T027`) depends only on **Phase 2** and can be developed in parallel with `US1`; background job wiring (`T028`–`T029`) integrates with `US1`'s `create_audit_job`.
- **User Story 3 (P3 — Fast Job Polling & Tenant-Isolated Report Retrieval)**: Integrates `AuditJob` / `Anomaly` records produced by `US1`/`US2` and adds preloaded demo sample seeding, polling/report endpoints, and the interactive React report view.

### Parallel Opportunities

- **Phase 1 (Setup)**: `T002`, `T003`, and `T004` can run in parallel alongside `T001`.
- **Phase 2 (Foundational)**: `T006` (`exceptions.py`), `T010` (`schemas/audit.py`), `T011` (`storage_service.py`), and `T012` (`frontend/src/types/audit.ts`) operate on independent files and can run in parallel.
- **Phase 3 (US1)**: Red-phase tests `T013`, `T014`, and `T015` can be authored in parallel; `T016` (`file_validator.py`), `T017` (`rate_limit.py`), and `T020` (`auditApi.ts`) can run in parallel.
- **Phase 4 (US2)**: Red-phase tests `T023` and `T024` can run in parallel.
- **Phase 5 (US3)**: Red-phase tests `T030` and `T031` can run in parallel; `T032` (`demo_seed.py`), `T035` (`auditApi.ts`), `T036` (`BenfordChart.tsx`), and `T037` (`AnomalyTable.tsx`) can all be built in parallel.

---

## Parallel Example: User Story 1 & User Story 3

```bash
# Launch all Red-Phase tests for User Story 1 in parallel:
Task: "T013 [P] [US1] Write contract tests validating POST /api/v1/audits in backend/tests/contract/test_audits_openapi.py"
Task: "T014 [P] [US1] Write unit tests for tiered upload size limits and magic bytes in backend/tests/unit/test_file_validator.py"
Task: "T015 [P] [US1] Write integration tests for POST /api/v1/audits in backend/tests/integration/test_audit_endpoints.py"

# Launch independent frontend & seed components for User Story 3 in parallel:
Task: "T032 [P] [US3] Implement idempotent preloaded demo sample seeding service in backend/app/services/demo_seed.py"
Task: "T036 [P] [US3] Implement BenfordChart component in frontend/src/components/BenfordChart.tsx"
Task: "T037 [P] [US3] Implement AnomalyTable component in frontend/src/components/AnomalyTable.tsx"
```

---

## Implementation Strategy

### MVP First (User Story 1 + Core Statistical Engine)

1. Complete **Phase 1: Setup** (`T001`–`T004`) and **Phase 2: Foundational** (`T005`–`T012`).
2. Complete **Phase 3: User Story 1** (`T013`–`T022`) following strict Red-Green-Refactor TDD and verify all ingestion security controls (`413`, `422`, magic bytes, formula neutralization).
3. Complete **Phase 4: User Story 2** (`T023`–`T029`) to activate asynchronous statistical auditing.
4. Complete **Phase 5: User Story 3** (`T030`–`T039`) to expose polling, full reports, preloaded demo sample audits, and the interactive React workspace.
5. Complete **Phase 6: Polish & Cross-Cutting Concerns** (`T040`–`T043`) to verify 100% OpenAPI parity and static analysis gates.
