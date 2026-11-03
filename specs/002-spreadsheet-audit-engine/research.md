# Phase 0 Research: Spreadsheet Ingestion & Statistical Auditing Engine

**Feature**: `002-spreadsheet-audit-engine`  
**Date**: 2026-10-30  
**Status**: Complete (All clarifications and technical decisions resolved)

---

## 1. Environment-Abstracted Async Execution & File Storage (Constitutional Compliance)

- **Decision**:
  - **Feature 002 Runtime Boundary (`LOCAL_UPLOAD_DIR` + FastAPI `BackgroundTasks`)**:
    - **`ENV=local` (Feature 002 active runtime & automated test boundary)**: Store validated uploads via `LocalStorageProvider` in `LOCAL_UPLOAD_DIR` (`/tmp/uploads` in Docker / OS temp directory on host), persist any caller-supplied `key_columns` (`JSONB` list of trimmed column names) directly on the `AuditJob` row (`audit_jobs.key_columns`), and dispatch background execution directly via FastAPI `BackgroundTasks` invoking `process_audit_job(job_id)` (`app/services/audit_service.py`) with only `job_id` so the queue payload remains lean and idempotent. The background worker opens its own independent `AsyncSession` from `get_session_factory()` (never reusing the request-scoped session after the HTTP response completes), reads `job.key_columns` from PostgreSQL, and deletes the temporary upload file in a `finally` block once processing transitions to `COMPLETED` or `FAILED`.
    - **`ENV=staging` / `ENV=production` (Deferred Cloud Infrastructure Milestone)**: Concrete Google Cloud Storage persistence (`GCS_UPLOAD_BUCKET` + `google-cloud-storage` SDK) and GCP Cloud Tasks OIDC worker dispatch (`CLOUD_TASKS_QUEUE_PATH` + `google-cloud-tasks` SDK) are explicitly scoped to a subsequent cloud deployment milestone (where missing/unavailable cloud storage drivers map to `503 Service Unavailable`). In Feature 002 (`T011`), `get_storage_provider(settings)` returns `GCSStorageProvider()` for `staging`/`production`, which intentionally raises `NotImplementedError` as an explicit boundary guard until the cloud deployment milestone lands.
    - **Canonical API Error Envelope (`main.py`)**: Register global exception handlers for `AuthError`, `RequestValidationError` (`422`), and `StarletteHTTPException` (`400` malformed multipart/request payloads, `404` unknown route, `405` method not allowed) so all HTTP error responses return the Quantis Cloud canonical `ErrorResponse` JSON envelope (`{"detail": "...", "error_code": "..."}`).
  - **Cloud Run Worker Concurrency & Memory Guard**: Wrap CPU- and memory-intensive Pandas/OpenPyXL parsing inside `asyncio.to_thread(...)` bounded by `asyncio.Semaphore(2)` (`AUDIT_WORKER_CONCURRENCY=2`) so at most 2 spreadsheets are parsed in memory concurrently per `512 MiB` Cloud Run container instance.
- **Rationale**:
  - Constitution Principle VI (*GCP FinOps & Scale-to-Zero Cost Guardrails*) strictly forbids Redis/Memorystore to maintain $0 idle cost and `< $10/month` total cloud spend.
  - Running Pandas DataFrame transformations inside `asyncio.to_thread` prevents blocking the FastAPI asyncio event loop during status polling (`GET /api/v1/audits/{job_id}`), satisfying `SC-003` (`< 200ms` p95 polling latency) and the `fastapi-async-review` skill rules.
- **Alternatives Considered**:
  - **Celery + Redis**: Rejected per Session 2026-10-30 Clarification #1 and Constitution Principle VI (Memorystore/Redis is strictly forbidden).
  - **Running Pandas directly on the async event loop**: Rejected because synchronous CPU-bound DataFrame operations would stall concurrent HTTP requests and health checks.

---

## 2. Synchronous Upload Validation: Tiered Size Limits, Magic Bytes & ZIP Bomb Guardrails

- **Decision**:
  - Accept spreadsheet uploads via `POST /api/v1/audits` (`multipart/form-data` with required `file: UploadFile` and optional `key_columns: str | None = Form(default=None)`), returning `202 Accepted` with `AuditJobResponse`.
  - **Tiered Size Enforcement (`FR-001`)**:
    - Read `UploadFile` in `64 KiB` chunks up to `max_bytes + 1`:
      - Standard users (`current_user.is_demo == False`): `MAX_UPLOAD_BYTES_STANDARD = 25 * 1024 * 1024` (`26,214,400` bytes).
      - Demo users (`current_user.is_demo == True`): `MAX_UPLOAD_BYTES_DEMO = 5 * 1024 * 1024` (`5,242,880` bytes).
    - If total bytes exceed the user's tier limit, abort immediately and return `413 Content Too Large` (`error_code="AUDIT_FILE_TOO_LARGE"`).
    - If the file is empty (`0` bytes), return `422 Unprocessable Content` (`error_code="AUDIT_FILE_INVALID"`).
  - **Magic-Byte & Container Verification (`FR-002`, Constitution Principle V)**:
    - **Extension check**: Lowercased filename must end with `.csv` or `.xlsx`; otherwise reject with `422 AUDIT_FILE_INVALID`.
    - **CSV magic-byte check**: Inspect the first `4,096` bytes:
      - Reject known binary signatures (`PK\x03\x04` ZIP, `MZ` Windows PE executable, `\x7fELF` Linux ELF, `%PDF` PDF, `\xd0\xcf\x11\xe0` OLE2 `.xls`, `\x89PNG`, `\xff\xd8\xff` JPEG).
      - Reject streams containing NUL bytes (`\x00`) or non-text control bytes (`0x01–0x08`, `0x0e–0x1f`), and verify valid UTF-8 (`utf-8-sig`) or `latin-1` text decoding with at least one header line and one data row.
    - **XLSX magic-byte & decompression bomb check**:
      - Verify the first 4 bytes equal `b"PK\x03\x04"` (ZIP local header signature).
      - Open with `zipfile.ZipFile` to verify `[Content_Types].xml` and at least one `xl/worksheets/sheet*.xml` entry exist, and verify that the sum of uncompressed `ZipInfo.file_size` across archive members does not exceed `MAX_XLSX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024` (`250 MiB`), blocking ZIP decompression bombs before OpenPyXL loads the workbook.
  - **Row Count Guardrails**:
    - Standard users: `MAX_ROWS_STANDARD = 100_000` data rows.
    - Demo users: `MAX_ROWS_DEMO = 25_000` data rows.
    - **Architectural Decision (Two-Stage Row Limit Handling)**:
      - If a row count violation or structural emptiness (`0` data rows) is detected **synchronously** during `POST /api/v1/audits` pre-flight validation, the endpoint rejects the upload immediately with `422 Unprocessable Content` (`error_code="AUDIT_FILE_INVALID"`, with a descriptive `detail` message).
      - If the dataset passes synchronous pre-flight checks (`202 Accepted`) and the row count violation (exceeding `MAX_ROWS_STANDARD` or `MAX_ROWS_DEMO`) or an empty/unreadable worksheet is discovered **asynchronously** during background `statistical_engine` DataFrame loading (`process_audit_job`), the worker transitions `AuditJob.status` to `"FAILED"` and sets a user-safe structured `AuditJob.error_message` (e.g., `"Spreadsheet exceeds the maximum allowed row limit of 100,000 rows for standard accounts."` or `"Spreadsheet exceeds the maximum allowed row limit of 25,000 rows for demo sessions."`), with `completed_at = now_utc`. No separate `AUDIT_ROW_LIMIT_EXCEEDED` HTTP `ErrorCode` exists in `openapi.yaml`.
- **Rationale**:
  - Satisfies `FR-001`, `FR-002`, `SC-001`, and `SC-005` by catching oversized files, spoofed executables, and ZIP bombs synchronously before background worker memory is allocated.
- **Alternatives Considered**:
  - **Trusting `UploadFile.content_type` or filename extension alone**: Rejected per Constitution Principle V (*Magic Bytes: Binary headers MUST be verified before ingestion rather than trusting file extensions*).

---

## 3. Column Header Sanitization & Formula Injection Neutralization

- **Decision**:
  - **Header Normalization & Deduplication (`FR-003`)**:
    1. Convert each raw header value to `str`, strip leading/trailing whitespace, and collapse internal whitespace/control characters (`[\r\n\t ]+`) to a single space.
    2. If a header starts with an executable formula trigger (`=`, `+`, `-`, `@`), record a `FORMULA_INJECTION` anomaly (`row_index=None`, `severity="CRITICAL"`) and neutralize the header by prepending a single quote (`'`) per `domain.md` and OWASP CSV Injection guidelines (avoiding silent character stripping or column renaming).
    3. If a header is empty or matches Pandas placeholder `^Unnamed:\s*\d+$`, replace it with `column_{1_based_index}`.
    4. Disambiguate duplicate headers deterministically in $O(N)$ time, preserving the original casing of the first occurrence and appending `_2`, `_3`, etc. on collisions (e.g., `["Amount", "Amount"] -> ["Amount", "Amount_2"]`) for clean reconciliation against source documents.
  - **Cell Formula Injection Detection & Neutralization vs. Ledger Balances (`FR-003`, Constitution Principle V)**:
    - Inspect all string/object cells across the dataset. A cell is flagged as `FORMULA_INJECTION` (`severity="CRITICAL"`) when its left-trimmed string starts with `=`, `+`, `-`, or `@` (including after leading whitespace, `\t`, `\r`, or `\n`) followed by executable syntax (alphanumeric characters, cell references, function invocations, or operators like `--125`, `=1+1`, `+cmd`, `-2+3`, `@SUM(A1)`) AND is not a valid signed numeric or currency literal (e.g., `-450.25`, `- 125.50`, `+12.5%`, `-$1,200.00`).
    - **GAAP/IFRS Zero-Balance Exemption**: Cells containing an isolated `-` or `+`, or `-`/`+` followed strictly by whitespace (e.g., `"-"`, `"+"`, `" - "`, `"-   "`), denote zero/nil balances in general ledgers and financial statements and MUST NOT trigger `FORMULA_INJECTION` findings or be prefixed with `'`.
    - Neutralize flagged cell values in memory and in persisted `observed_value` fields by prepending a single quote `'` (e.g., `'=CMD|' /C calc'!A0`) so downstream UI tables and Excel exports cannot execute formulas.
- **Rationale**:
  - Directly enforces OWASP CSV/Spreadsheet Formula Injection defense and Constitution Principle V while avoiding false positives on legitimate negative financial figures (`-125.00`).
- **Alternatives Considered**:
  - **Flagging every cell starting with `-` without numeric check**: Rejected because negative numbers in CSVs start with `-` and would cause massive false positives in financial ledgers.

---

## 4. Deterministic Statistical Auditing Engine Math (Benford's Law, IQR, Modified Z-Score, Duplicates)

- **Decision**:
  - **1. Benford's Law First-Digit Analysis (`FR-006`)**:
    - **Eligibility**: Numeric columns with at least `BENFORD_MIN_SAMPLE_SIZE = 30` finite positive values ($x > 0$). Columns with $< 30$ positive values record `status: "INSUFFICIENT_SAMPLE_SIZE"` in `metadata_summary.benford_analyses`.
    - **Leading Digit Extraction**: For each finite $x > 0$, extract the first significant base-10 digit $d \in \{1, \dots, 9\}$ deterministically via `int(f"{float(x):.12e}"[0])`, avoiding floating-point $\log_{10}$ boundary drift.
    - **Expected Distribution & Chi-Square Goodness-of-Fit ($df = 8$)**:
      - Expected probability: $P(d) = \log_{10}(1 + 1/d)$ for $d \in \{1, \dots, 9\}$.
      - Expected count: $E_d = N \times P(d)$; Observed count: $O_d$.
      - Test statistic: $\chi^2 = \sum_{d=1}^{9} \frac{(O_d - E_d)^2}{E_d}$.
      - **Closed-Form Exact p-value ($df = 8$)**: Because $df = 8$ is an even integer ($df / 2 = 4$), the exact upper-tail survival probability of the Chi-Square distribution is computed analytically via the Poisson-gamma identity using Python's `math.exp` (zero `scipy` dependency required):
        $$p = e^{-\chi^2 / 2} \left(1 + \frac{\chi^2}{2} + \frac{(\chi^2)^2}{8} + \frac{(\chi^2)^3}{48}\right)$$
      - **Threshold**: At $\alpha = 0.05$ ($df = 8$), the critical value is $\chi^2_{0.05, 8} = 15.507313$. When $\chi^2 > 15.507313$ ($p < 0.05$), emit a `BENFORD_VIOLATION` anomaly (`severity="HIGH"` if $p < 0.01$ / $\chi^2 > 20.090235$, else `"MEDIUM"`).
  - **2. Outlier Detection (`FR-007`)**:
    - **Tukey's IQR (`OUTLIER_IQR`)**:
      - For numeric columns with $\ge 4$ non-null values, compute $Q_1$ (25th percentile) and $Q_3$ (75th percentile) using deterministic linear interpolation (`np.percentile(..., method="linear")`), $\text{IQR} = Q_3 - Q_1$.
      - When $\text{IQR} > 0$, flag values $< Q_1 - 1.5 \times \text{IQR}$ or $> Q_3 + 1.5 \times \text{IQR}$ (`severity="HIGH"` when outside outer fences $Q_1 - 3.0 \times \text{IQR}$ / $Q_3 + 3.0 \times \text{IQR}$, else `"MEDIUM"`).
    - **Modified Z-Score (`OUTLIER_MODIFIED_ZSCORE`)**:
      - Compute sample median $\tilde{x}$ and $\text{MAD} = \text{median}(|X - \tilde{x}|)$.
      - When $\text{MAD} > 0$, compute $M_i = \frac{0.6745 \times (x_i - \tilde{x})}{\text{MAD}}$ and flag rows where $|M_i| > 3.5$ (`severity="HIGH"` when $|M_i| > 5.0$, else `"MEDIUM"`).
      - When $\text{MAD} == 0$ and sample standard deviation $s > 0$, fall back to standard $Z_i = \frac{x_i - \bar{x}}{s}$ and flag rows where $|Z_i| > 3.0$ (`details={"method": "standard_zscore_fallback"}`).
  - **3. Exact & Partial Duplicate Row Identification (`FR-008`)**:
    - **Exact Duplicates (`DUPLICATE_EXACT`)**: Identify rows that are 100% identical across all columns. For each duplicate group of size $\ge 2$, flag every row after the first occurrence (`severity="MEDIUM"`, referencing `first_row_index` and `group_size`).
    - **Partial Duplicates (`DUPLICATE_PARTIAL`)**: Use caller-supplied `key_columns` if provided on `POST /api/v1/audits`; otherwise deterministically select sanitized headers matching identifier tokens (`id`, `uuid`, `code`, `invoice`, `inv`, `transaction`, `txn`, `ref`, `reference`, `number`, `num`, `no`, `sku`, `account`, `email`, `po`) or non-float composite keys when `1 <= len(keys) < column_count`. Rows with non-null key values that collide on `key_columns` but are NOT exact full-row duplicates are flagged as `DUPLICATE_PARTIAL` (`severity="HIGH"`).
- **Rationale**:
  - Using the exact closed-form gamma series for $df = 8$ delivers IEEE 754 `float64` exactness while keeping the container image ~120 MB smaller by avoiding `scipy`.
  - Combining Tukey's IQR and MAD-based Modified Z-Score (with standard Z-Score fallback when $\text{MAD} = 0$) satisfies both the Feature 002 prompt and Constitution `Core Tech Stack`.

---

## 5. High-Volume Anomaly Persistence Cap & Preloaded Demo Samples

- **Decision**:
  - **Capped Relational Persistence (`FR-009`)**:
    - Always compute and store **exact** aggregate counts per anomaly category and per column inside `AuditJob.metadata_summary` (`anomaly_counts_by_type`, `anomaly_counts_by_severity`, `total_detected_anomalies`).
    - Persist at most `MAX_PERSISTED_ANOMALIES_PER_JOB = 1_000` individual rows in the `anomalies` table per `AuditJob`, deterministically sorted by severity weight (`CRITICAL=4`, `HIGH=3`, `MEDIUM=2`, `LOW=1`) descending, `row_index` ascending (`NULLS FIRST` for column-level Benford findings), `column_name` ascending, and `anomaly_type` ascending.
  - **Idempotent Preloaded Demo Sample Seeding (`FR-010`)**:
    - Seed two deterministic read-only sample `AuditJob` records (`is_sample = True`, `user_id = None`) with fixed UUIDv5 primary keys and realistic financial anomalies (`Q3_2026_Accounts_Payable_Ledger.xlsx` and `FY2026_Travel_Expense_Reimbursements.csv`) when a demo session lists or inspects audits.
    - Enforce strict tenant isolation across `GET /api/v1/audits`, `GET /api/v1/audits/{job_id}`, and `GET /api/v1/audits/{job_id}/report`: standard users can access only `audit_job.user_id == current_user.id`; demo users (`current_user.is_demo == True`) can access `audit_job.user_id == current_user.id OR audit_job.is_sample == True`. All other lookups return `404 Not Found` (`AUDIT_JOB_NOT_FOUND`).
- **Rationale**:
  - Protects Neon PostgreSQL Free Tier (`0.5 GB` storage ceiling) against runaway row insertions on noisy 100,000-row uploads while preserving exact mathematical totals and fast paginated/filterable report queries.
