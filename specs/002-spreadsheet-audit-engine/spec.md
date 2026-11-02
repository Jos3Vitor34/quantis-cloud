# Feature Specification: Spreadsheet Ingestion & Statistical Auditing Engine

**Feature Branch**: `002-spreadsheet-audit-engine`

**Created**: 2026-10-30

**Status**: Draft

**Input**: User description: "Create the feature specification for Feature 002: Spreadsheet Ingestion & Statistical Auditing Engine. Scope: Allow authenticated users and demo sessions to upload tabular datasets (CSV and XLSX, up to 25MB for users, 5MB for demo). Validate file structure, MIME magic-bytes, and sanitize column headers. Background asynchronous processing with Celery and Redis to extract dataset metadata and execute statistical auditing. Statistical engine runs Benford's Law (first digit distribution with Chi-square goodness-of-fit), outlier detection (Tukey's IQR and Modified Z-Score), and exact/partial duplicate row identification. Store results deterministically in PostgreSQL with full tenant isolation. Provide fast polling and report retrieval endpoints matching OpenAPI 3.1 contracts."

## Clarifications

### Session 2026-10-30

- Q: How should asynchronous audit execution and spreadsheet file ingestion be orchestrated across local development and cloud production? → A: Constitutional Serverless Abstraction (`FastAPI BackgroundTasks` bounded by `asyncio.Semaphore(AUDIT_WORKER_CONCURRENCY)` + `LocalStorageProvider` in `LOCAL_UPLOAD_DIR` `/tmp/uploads` for Feature 002's runtime boundary; `GCSStorageProvider` hook reserved in `storage_service.py` with concrete `GCP Cloud Storage` (`GCS_UPLOAD_BUCKET`) and `GCP Cloud Tasks` OIDC worker adapter explicitly scoped to a subsequent cloud deployment milestone, maintaining zero Redis/Celery dependency).
- Q: Which REST endpoint contract should be used for uploading spreadsheets, polling job status, and retrieving audit reports? → A: Streamed Multipart Upload + Clean REST Resource Paths (`POST /api/v1/audits` via `multipart/form-data` returning `202 Accepted` after synchronous size & magic-byte validation, `GET /api/v1/audits` to list jobs, `GET /api/v1/audits/{job_id}` for fast status polling, and `GET /api/v1/audits/{job_id}/report` for the full report and anomalies).
- Q: How should the statistical engine determine which columns to use when checking for partial duplicate rows? → A: Optional `key_columns` + Deterministic Heuristic Fallback (`POST /api/v1/audits` accepts an optional `key_columns` form field; when omitted, the engine deterministically selects candidate key columns matching identifier/reference naming patterns such as `id`, `invoice`, `transaction`, `ref`, `code`, `email`, or non-float composite keys).
- Q: How should the system handle high-volume anomaly storage and report retrieval when a large spreadsheet produces thousands of findings? → A: Exact Summary Counts + Capped Relational Rows (1,000/job) + Filterable Report (store exact total counts per category/column in `AuditJob.metadata_summary`, persist up to 1,000 relational `Anomaly` records per job ordered deterministically by severity and row index, and support optional filtering/pagination on `GET /api/v1/audits/{job_id}/report`).
- Q: Should Feature 002 include both the React workspace UI (upload dropzone, live status polling, and interactive statistical report view) and preloaded read-only sample audit records for 1-Click Recruiter Demo sessions? → A: Full Vertical Slice (Backend ingestion & statistical engine + idempotent seeding of preloaded sample `AuditJob` & `Anomaly` records with `is_sample = true` for demo sessions + React workspace UI for upload, live polling, and report inspection).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Tiered Spreadsheet Ingestion & Structural Validation (Priority: P1)

An authenticated financial analyst or a temporary 1-Click Recruiter Demo evaluator uploads a tabular financial dataset (`.csv` or `.xlsx`) to initiate an automated audit. The system enforces role-based file size limits (up to 25 MB for registered users and up to 5 MB for demo sessions), verifies that the file's binary magic bytes match its declared format, validates tabular structure, sanitizes column headers, neutralizes spreadsheet formula injection patterns, and queues an asynchronous audit job so the user receives an immediate job tracking identifier without waiting for heavy statistical calculations to finish.

**Why this priority**: Secure, validated spreadsheet ingestion is the foundational entry point for all downstream analytical auditing. Without reliable file validation, header sanitization, and non-blocking job creation, users cannot safely submit datasets for analysis.

**Independent Test**: Can be fully tested by submitting valid and invalid `.csv` and `.xlsx` files under both standard and demo user sessions, verifying that oversized or spoofed files are rejected immediately, column headers and formula-prefixed cells are sanitized, and valid uploads return a tracked audit job in `PENDING` or `PROCESSING` state.

**Acceptance Scenarios**:

1. **Given** an authenticated standard user, **When** they upload a valid `.csv` or `.xlsx` spreadsheet up to 25 MB, **Then** the system validates the binary header and tabular structure, sanitizes column headers, creates a tenant-scoped audit job, initiates asynchronous processing, and immediately returns the created job summary.
2. **Given** an active 1-Click Recruiter Demo session (`is_demo = true`), **When** the evaluator uploads a valid `.csv` or `.xlsx` spreadsheet up to 5 MB, **Then** the system accepts the file and creates a demo-scoped audit job; **When** they attempt to upload a file larger than 5 MB, **Then** the system rejects the upload with a clear file-size limit error.
3. **Given** any authenticated user, **When** they upload a file exceeding 25 MB, an unsupported file format, or a file whose binary magic bytes do not match a valid CSV text stream or XLSX ZIP/OOXML container, **Then** the system rejects the upload before statistical processing and returns an actionable validation error.
4. **Given** a spreadsheet containing untrimmed, blank, or duplicate column headers or cells starting with formula control characters (`=`, `+`, `-`, `@`), **When** the file is ingested, **Then** the system normalizes and deduplicates column names and neutralizes formula injection prefixes while logging formula injection anomalies for audit visibility.

---

### User Story 2 - Deterministic Statistical Auditing Engine (Priority: P2)

Once an uploaded spreadsheet is queued for processing, the background statistical engine extracts dataset metadata (row count, column count, inferred column types, and missing value counts) and runs deterministic mathematical analyses across the dataset: Benford's Law first-digit distribution with Chi-square ($\chi^2$) goodness-of-fit testing on eligible numeric columns, outlier detection using both Tukey's Interquartile Range (IQR) and Modified Z-Score, and exact as well as partial duplicate row identification. When processing finishes, all metrics and anomaly records are deterministically persisted and the audit job transitions to `COMPLETED`.

**Why this priority**: Deterministic statistical anomaly detection is the core business value of Quantis Cloud, replacing error-prone manual spreadsheet spot-checks with repeatable mathematical verification.

**Independent Test**: Can be tested independently by feeding curated reference datasets containing known Benford deviations, seeded numeric outliers, and exact/partial duplicate rows into the auditing engine and verifying that 100% of expected anomalies, test statistics, and metadata summaries are deterministically produced and persisted.

**Acceptance Scenarios**:

1. **Given** a queued audit job containing numeric financial columns with sufficient positive non-zero values, **When** the background statistical engine processes the dataset, **Then** it computes the observed first-digit (`1` through `9`) frequency distribution against expected Benford's Law proportions, calculates the Chi-square ($\chi^2$) goodness-of-fit statistic and p-value/threshold result, and records a Benford anomaly when the deviation exceeds the significance threshold.
2. **Given** a dataset containing extreme numeric values, **When** the statistical engine executes outlier analysis, **Then** it identifies and records outliers using both Tukey's IQR fences ($< Q_1 - 1.5 \times \text{IQR}$ or $> Q_3 + 1.5 \times \text{IQR}$) and Modified Z-Score based on Median Absolute Deviation ($|M_i| > 3.5$), capturing row index, column name, observed value, and calculated score/bounds.
3. **Given** a dataset containing repeated records, **When** the statistical engine executes duplicate analysis, **Then** it identifies both exact full-row duplicates (identical values across all columns) and partial duplicates (identical values across inferred or designated key columns while differing in non-key attributes) and persists each anomaly with the colliding row indices.
4. **Given** an unreadable, corrupted, or structurally empty dataset discovered during asynchronous execution, **When** processing fails, **Then** the system transitions the audit job status to `FAILED` with a clear, user-safe failure reason without crashing the background worker or leaking internal stack traces.

---

### User Story 3 - Fast Job Polling & Tenant-Isolated Audit Report Retrieval (Priority: P3)

An authenticated user or demo evaluator monitors the progress of their submitted spreadsheet audit in real time via a lightweight polling endpoint and, once completed, retrieves the full structured audit report (dataset metadata, column profiles, Benford's Law summary, and categorized anomaly findings) or lists their historical audit jobs with strict tenant isolation.

**Why this priority**: Delivering responsive status updates and structured, isolated report views closes the loop from file ingestion to actionable financial insights.

**Independent Test**: Can be tested by creating audit jobs under two distinct user accounts and a demo session, polling job statuses through completion, verifying full report retrieval for the owning user, confirming preloaded sample access for the demo user, and verifying that cross-tenant access attempts are denied.

**Acceptance Scenarios**:

1. **Given** an authenticated user with an in-progress or completed audit job, **When** the client polls the job status endpoint, **Then** the system returns the current lifecycle state (`PENDING`, `PROCESSING`, `COMPLETED`, or `FAILED`), progress/timing metadata, and high-level anomaly counts with minimal latency.
2. **Given** an audit job in `COMPLETED` status owned by the authenticated user, **When** the user requests the detailed audit report, **Then** the system returns the complete deterministic report including dataset metadata, sanitized column summaries, Benford's Law distribution and Chi-square goodness-of-fit metrics, outlier statistics, and categorized anomalies (with pagination/filtering support).
3. **Given** User A and User B with separate accounts, **When** User A attempts to poll the status or retrieve the audit report of an `AuditJob` belonging to User B, **Then** the system denies access (`404 Not Found`) and reveals zero information about User B's job.
4. **Given** an active 1-Click Recruiter Demo user (`is_demo = true`), **When** they list or view audit jobs, **Then** they can inspect both the preloaded read-only sample audit reports and any audit jobs created within their own active demo session, but cannot view jobs created by other demo sessions or standard users.

---

### Edge Cases

- **Spoofed MIME Types & Magic-Byte Mismatches**: A malicious or mistaken user renames an executable, HTML file, or arbitrary binary to `.csv` or `.xlsx`. The ingestion validator inspects the raw magic bytes (rejecting binary control bytes in CSVs and requiring a valid ZIP `PK\x03\x04` signature with OOXML workbook entries for XLSX) before loading the file into the parser.
- **Spreadsheet Formula Injection (`=`, `+`, `-`, `@`)**: Cells or headers starting with formula triggers (including after leading whitespace/tab characters) are neutralized so they cannot execute formulas when opened in spreadsheet software, and are flagged as `FORMULA_INJECTION` anomalies in the audit report.
- **Degenerate Numeric Columns (Zero Variance / Small Sample Size)**: Numeric columns where all values are identical ($\text{IQR} = 0$ and $\text{MAD} = 0$) or columns with fewer than the minimum required positive non-zero observations for Benford's Law (default: 30 observations) must not trigger division-by-zero failures; the engine marks Benford analysis as skipped/insufficient-sample for that column and handles zero-MAD columns gracefully.
- **Messy, Missing, or Duplicate Column Headers**: Spreadsheets with leading/trailing whitespace in headers, empty header cells (`Unnamed: 0`), or duplicate column names (`Amount`, `Amount`) have headers deterministically normalized and disambiguated (e.g., `amount`, `amount_2`) so column references in anomaly findings remain unambiguous.
- **Row Count & Decompression Bomb Guardrails**: Spreadsheets that pass the compressed file size limit (e.g., a highly compressed 5 MB `.xlsx` expanding to millions of rows in memory) are bounded by a hard maximum row limit (default: 100,000 rows for standard users, 25,000 rows for demo users) to prevent memory exhaustion.
- **Expired Demo Session During Polling**: If a demo user's 1-hour hard session TTL expires while an audit job is running or being viewed, subsequent polling or report retrieval requests are rejected with `401 Unauthorized` (`AUTH_DEMO_SESSION_EXPIRED`).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST allow authenticated users (`is_demo = false`) to upload tabular datasets in `.csv` and `.xlsx` formats up to **25 MB** via `POST /api/v1/audits` (`multipart/form-data`), and allow authenticated 1-Click Recruiter Demo users (`is_demo = true`) to upload `.csv` and `.xlsx` datasets up to **5 MB**, rejecting oversized uploads synchronously with a standardized payload-too-large error (`413 Content Too Large`).
- **FR-002**: System MUST validate uploaded files synchronously during `POST /api/v1/audits` prior to queueing statistical processing by verifying binary magic bytes (valid UTF-8/ASCII printable text stream for `.csv`; valid ZIP/OOXML header signature and workbook structure with `<= 250 MiB` uncompressed size for `.xlsx`), rejecting corrupted, empty, or disguised non-spreadsheet files synchronously with `422 Unprocessable Content` (`error_code="AUDIT_FILE_INVALID"`). Tiered maximum data row limits (`100,000` rows for standard users; `25,000` rows for demo users) MUST be enforced either synchronously during upload (`422 AUDIT_FILE_INVALID`) or during asynchronous DataFrame parsing by transitioning the `AuditJob` status to `FAILED` with a clear, user-safe `error_message`.
- **FR-003**: System MUST sanitize all column headers (trimming whitespace, collapsing internal control characters, assigning deterministic fallback names to blank headers, and disambiguating duplicate header names) and neutralize spreadsheet formula injection payloads in cells or headers starting with `=`, `+`, `-`, or `@` (recording detected formula triggers as `FORMULA_INJECTION` anomalies).
- **FR-004**: System MUST execute dataset metadata extraction and statistical auditing asynchronously using FastAPI `BackgroundTasks` (guarded by `asyncio.Semaphore(settings.AUDIT_WORKER_CONCURRENCY)` and `asyncio.to_thread`) and the `StorageProvider` abstraction (`LocalStorageProvider` writing to `LOCAL_UPLOAD_DIR` in `ENV=local`, with `GCSStorageProvider` reserved as a `NotImplementedError` hook for a subsequent GCP Cloud Deployment milestone) so that `POST /api/v1/audits` returns immediately (`202 Accepted`) with an `AuditJob` summary in `PENDING` or `PROCESSING` state.
- **FR-005**: System MUST extract and persist dataset metadata for every valid spreadsheet, including total row count, total column count, sanitized column names, inferred data type per column (`NUMERIC`, `CATEGORICAL`, `DATETIME`, `BOOLEAN`, `EMPTY`), and missing/null value count per column.
- **FR-006**: System MUST execute **Benford's Law First-Digit Analysis** on eligible numeric columns (columns containing at least 30 positive non-zero numeric values spanning multiple orders of magnitude or numeric financial series), computing observed vs. expected frequencies for leading digits `1`–`9`, the Chi-square ($\chi^2$) goodness-of-fit test statistic (8 degrees of freedom), p-value, and conformity status (flagging statistically significant deviations at $\alpha = 0.05$, $\chi^2 > 15.507$).
- **FR-007**: System MUST execute deterministic **Outlier Detection** on numeric columns using both **Tukey's Interquartile Range (IQR)** method (flagging values $< Q_1 - 1.5 \times \text{IQR}$ or $> Q_3 + 1.5 \times \text{IQR}$) and **Modified Z-Score** using Median Absolute Deviation ($\text{MAD}$, flagging values where $|0.6745 \times (x_i - \text{median}) / \text{MAD}| > 3.5$, with fallback to standard $Z\text{-Score} > 3.0$ when $\text{MAD} = 0$ and standard deviation $> 0$).
- **FR-008**: System MUST execute **Duplicate Row Identification** to detect both **Exact Duplicates** (100% identical normalized values across all columns) and **Partial Duplicates** (identical values across user-supplied `key_columns` matched against raw or sanitized headers on `POST /api/v1/audits` or, when omitted or no supplied names match, deterministically inferred candidate key columns matching identifier/reference naming patterns or non-float composite keys, while differing in at least one remaining column), recording the affected row numbers and duplicate group references.
- **FR-009**: System MUST deterministically persist `AuditJob` and `Anomaly` entities in relational storage, storing exact aggregate anomaly counts per category and column in `AuditJob.metadata_summary` while persisting up to **1,000** relational `Anomaly` records per job (deterministically ordered by severity descending, then `row_index` ascending, then `column_name` ascending), ensuring that identical input spreadsheets always produce identical statistical metrics and anomaly findings.
- **FR-010**: System MUST enforce strict tenant isolation across all audit endpoints: standard users MUST only list, poll, or retrieve `AuditJob` and `Anomaly` records where `audit_job.user_id == current_user.id`; demo users (`is_demo = true`) MAY additionally read preloaded sample `AuditJob` records (`is_sample = true`, seeded idempotently with realistic financial anomalies) in read-only mode. Any unauthorized cross-tenant access attempt MUST return `404 Not Found`.
- **FR-011**: System MUST expose the canonical REST endpoints `POST /api/v1/audits` (multipart upload returning `202 Accepted`), `GET /api/v1/audits` (list user's audit jobs and demo sample jobs), `GET /api/v1/audits/{job_id}` (fast job status polling), and `GET /api/v1/audits/{job_id}/report` (full audit report with optional `anomaly_type`, `severity`, `limit`, and `offset` query parameters for anomaly filtering and pagination) strictly conforming to `specs/openapi.yaml` and `specs/domain.md`, and provide a corresponding React workspace UI for spreadsheet upload, live status polling, and interactive report and anomaly inspection.
- **FR-012**: All specification documents, database schemas, API contracts, error codes, and user-facing diagnostic messages for this feature MUST be written 100% in English.

### Key Entities *(include if feature involves data)*

- **`AuditJob` (`audit_jobs`)**: Represents an asynchronous spreadsheet ingestion and statistical auditing job. Key attributes: unique identifier (`id`), owning user reference (`user_id`), read-only demo sample indicator (`is_sample`), original file name (`filename`), file format (`file_format`: `CSV` or `XLSX`), file size in bytes (`file_size_bytes`), job lifecycle status (`status`: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`), total row count (`row_count`), total column count (`column_count`), structured dataset metadata & Benford/column statistical summary (`metadata_summary`), total anomaly count (`anomaly_count`), failure message (`error_message`), creation timestamp (`created_at`), and completion timestamp (`completed_at`).
- **`Anomaly` (`anomalies`)**: Represents a single deterministic statistical or structural finding associated with an `AuditJob`. Key attributes: unique identifier (`id`), parent job reference (`audit_job_id`), anomaly type (`anomaly_type`: `BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`), severity level (`severity`: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), 1-based spreadsheet row index (`row_index`, nullable for column-level findings like Benford's Law), sanitized column name (`column_name`, nullable for full-row duplicates), raw/sanitized observed value (`observed_value`), expected reference or statistical score (`expected_or_threshold`), structured context payload (`details`), and creation timestamp (`created_at`).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Authenticated users and demo evaluators receive an initial audit job tracking response within **2 seconds** of completing a valid spreadsheet upload (up to 25 MB for standard users and 5 MB for demo users).
- **SC-002**: Background statistical auditing completes end-to-end processing in under **15 seconds** for a 10,000-row spreadsheet and under **45 seconds** for a 100,000-row spreadsheet.
- **SC-003**: Job status polling requests return current lifecycle state and summary counts in under **200 milliseconds** (p95), allowing smooth progress feedback in the user interface.
- **SC-004**: The statistical engine achieves **100% deterministic reproducibility**: running the same dataset through the engine multiple times yields bit-for-bit identical Benford Chi-square statistics, IQR bounds, Modified Z-Scores, and duplicate row sets.
- **SC-005**: **100%** of oversized files, magic-byte-spoofed files, formula injection payloads, and cross-tenant job access attempts are blocked and verified by automated security and contract test suites.
- **SC-006**: **100%** of ingestion, polling, and report retrieval endpoints and payloads conform 1:1 with `specs/domain.md` and `specs/openapi.yaml`.

## Assumptions

- **Constitutional Infrastructure Alignment (Background Execution & Storage Boundary)**: In compliance with the Quantis Cloud Constitution (Principles V and VI), Feature 002's runtime boundary uses `LocalStorageProvider` (`LOCAL_UPLOAD_DIR`, `/tmp/uploads`) and FastAPI `BackgroundTasks` with `asyncio.Semaphore(AUDIT_WORKER_CONCURRENCY)` (`2`) + `asyncio.to_thread` rather than Redis/Celery. Concrete `ENV=staging`/`ENV=production` GCP infrastructure adapters (`GCSStorageProvider` backed by `GCS_UPLOAD_BUCKET` and GCP Cloud Tasks OIDC worker dispatch) are explicitly scoped to a subsequent cloud deployment milestone; within Feature 002, `GCSStorageProvider` intentionally raises `NotImplementedError`.
- **Maximum Row Guardrails**: To protect serverless worker memory against decompression bombs, standard user uploads (up to 25 MB) default to a maximum of 100,000 data rows, and demo user uploads (up to 5 MB) default to a maximum of 25,000 data rows.
- **Benford's Law Eligibility Threshold**: A numeric column is eligible for Benford's Law first-digit Chi-square analysis when it contains at least 30 positive non-zero values; columns with fewer than 30 valid values are recorded in metadata as `INSUFFICIENT_SAMPLE_SIZE` rather than raising a false-positive violation.
- **Partial Duplicate Detection Strategy**: `POST /api/v1/audits` accepts an optional `key_columns` form field; when omitted, the engine deterministically selects candidate key columns matching identifier/reference naming patterns (`id`, `invoice`, `transaction`, `ref`, `code`, `email`, etc.) or non-float composite keys and flags rows sharing identical values across those keys while differing in other columns.
- **Multi-Sheet XLSX Behavior**: For `.xlsx` workbooks containing multiple worksheets, the engine audits the first visible non-empty worksheet by default and records the audited sheet name in the job metadata.
