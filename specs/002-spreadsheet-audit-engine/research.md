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
  - **Cloud Run Worker Concurrency & Memory Guard**: Wrap CPU- and memory-intensive spreadsheet parsing inside `asyncio.to_thread(...)` bounded by `asyncio.Semaphore(1)` (`AUDIT_WORKER_CONCURRENCY=1` default) so at most 1 spreadsheet (~229 MiB peak for 100k × 25 numeric columns) is parsed in memory at a time per `512 MiB` Cloud Run container instance (`max-instances=2` provides up to 2 parallel worker slots across the service while keeping each container strictly under `512 MiB` per Constitution Principle VI).
- **Rationale**:
  - Constitution Principle VI (*GCP FinOps & Scale-to-Zero Cost Guardrails*) strictly forbids Redis/Memorystore to maintain $0 idle cost and `< $10/month` total cloud spend, and caps container memory at `512 MiB`.
  - Running spreadsheet transformations inside `asyncio.to_thread` bounded by `Semaphore(1)` prevents both OOM kills on 100k-row uploads and event-loop stalls during status polling (`GET /api/v1/audits/{job_id}`), satisfying `SC-003` (`< 200ms` p95 polling latency) and the `fastapi-async-review` skill rules.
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
    - **CSV Delimiter Auto-Detection**:
      - Inspect the first `4,096` characters of decoded CSV text via `csv.Sniffer().sniff(text[:4096], delimiters=",;\t")` to support comma (`,`), European/ERP semicolon (`;`), and tab (`\t`) delimiters. Fall back deterministically to `csv.excel` (delimiter `","`) whenever `csv.Error` is raised (such as single-column CSV files).
    - **XLSX magic-byte & decompression bomb check**:
      - Verify the first 4 bytes equal `b"PK\x03\x04"` (ZIP local header signature).
      - Open with `zipfile.ZipFile` to verify `[Content_Types].xml` and at least one `xl/worksheets/sheet*.xml` entry exist, and verify that the sum of uncompressed `ZipInfo.file_size` across archive members does not exceed `MAX_XLSX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024` (`250 MiB`), blocking ZIP decompression bombs before OpenPyXL loads the workbook.
  - **Row & Column Count Guardrails**:
    - Standard users: `MAX_ROWS_STANDARD = 100_000` data rows and `MAX_COLUMNS_STANDARD = 100` columns.
    - Demo users: `MAX_ROWS_DEMO = 25_000` data rows and `MAX_COLUMNS_DEMO = 50` columns.
    - **Architectural Decision (Two-Stage Row & Column Limit Handling)**:
      - If a row/column count violation or structural emptiness (`0` data rows) is detected **synchronously** during `POST /api/v1/audits` pre-flight validation, the endpoint rejects the upload immediately with `422 Unprocessable Content` (`error_code="AUDIT_FILE_INVALID"`, with a descriptive `detail` message).
      - If the dataset passes synchronous pre-flight checks (`202 Accepted`) and a row limit violation (exceeding `MAX_ROWS_STANDARD` or `MAX_ROWS_DEMO`), a column limit violation (exceeding `MAX_COLUMNS_STANDARD` or `MAX_COLUMNS_DEMO` as rows are scanned, aborting immediately before padding/profiling), or an empty/unreadable worksheet is discovered **asynchronously** during background `statistical_engine` table loading (`process_audit_job`), the worker transitions `AuditJob.status` to `"FAILED"` and sets a user-safe structured `AuditJob.error_message`:
        - Row limit: `"Spreadsheet exceeds the maximum allowed row limit of 100,000 rows for standard accounts."` / `"Spreadsheet exceeds the maximum allowed row limit of 25,000 rows for demo sessions."`
        - Column limit: `"Spreadsheet exceeds the maximum allowed column limit of 100 columns for standard accounts."` / `"Spreadsheet exceeds the maximum allowed column limit of 50 columns for demo sessions."`
      - No separate `AUDIT_ROW_LIMIT_EXCEEDED` or `AUDIT_COLUMN_LIMIT_EXCEEDED` HTTP `ErrorCode` exists in `openapi.yaml`.
- **Rationale**:
  - Satisfies `FR-001`, `FR-002`, `SC-001`, and `SC-005` by catching oversized files, wide-column OOM payloads (e.g., 200,000 columns or a stray cell at column `XFD`), spoofed executables, and ZIP bombs before worker memory is exhausted.
- **Alternatives Considered**:
  - **Trusting `UploadFile.content_type` or filename extension alone**: Rejected per Constitution Principle V (*Magic Bytes: Binary headers MUST be verified before ingestion rather than trusting file extensions*).

---

## 3. Column Header Sanitization, Formula Injection Neutralization & Legitimate XLSX Formulas

- **Decision**:
  - **Header Normalization & Deduplication (`FR-003`)**:
    1. Convert each raw header value to `str`, strip leading/trailing whitespace, and collapse internal whitespace/control characters (`[\r\n\t ]+`) to a single space.
    2. If a header starts with an executable formula trigger (`=`, `+`, `-`, `@`), record a `FORMULA_INJECTION` anomaly (`row_index=None`, `severity="CRITICAL"`) and neutralize the header by prepending a single quote (`'`) per `domain.md` and OWASP CSV Injection guidelines (avoiding silent character stripping or column renaming).
    3. If a header is empty or matches Pandas placeholder `^Unnamed:\s*\d+$`, replace it with `column_{1_based_index}`.
    4. Disambiguate duplicate headers deterministically in $O(N)$ time, preserving the original casing of the first occurrence and appending `_2`, `_3`, etc. on collisions (e.g., `["Amount", "Amount"] -> ["Amount", "Amount_2"]`) for clean reconciliation against source documents.
  - **Cell Formula Injection Detection vs. Ledger Balances & Benign XLSX Formulas (`FR-003`, Constitution Principle V)**:
    - **CSV Cells & Plain String Triggers**: In `.csv` files (where formulas never belong in data exports), any cell whose left-trimmed text starts with `=`, `+`, `-`, or `@` followed by executable syntax AND is not an isolated `-`/`+` (or `-`/`+` followed strictly by whitespace, denoting GAAP/IFRS zero balances) or a valid signed numeric/currency literal in point or comma format (e.g., `-450.25`, `- 125.50`, `+12.5%`, `-$1,200.00`, `-1.245,80`, `- 1.245,80`, `-R$ 1.245,80`, `+12,5%`) is flagged as `FORMULA_INJECTION` (`severity="CRITICAL"`) and neutralized with a leading `'`.
    - **XLSX Benign Standard Formulas vs. Dangerous Formula Injection**:
      - In `.xlsx` workbooks, standard in-sheet computational formulas (`=SUM(A1:A10)`, `=A2*B2`, `=ROUND(...)`, `=IF(...)`, `=VLOOKUP(...)`) are normal workbook constructs and MUST NOT be flagged as `FORMULA_INJECTION` so formula-driven workbooks do not saturate the 1,000-anomaly cap.
      - An `.xlsx` cell is flagged as `FORMULA_INJECTION` (`severity="CRITICAL"`) if and only if:
        1. It is a formula or formula-prefixed string matching **dangerous external/command/network vectors** (`is_dangerous_xlsx_formula`): Dynamic Data Exchange (DDE) pipe or bang syntax (`|`, `!` preceded by a program/topic or unquoted external reference, `cmd`, `powershell`, `msexe`, `sh`, `bash`), dangerous external/system functions (`WEBSERVICE`, `FILTERXML`, `HYPERLINK`, `CALL`, `REGISTER`, `REGISTER.ID`, `EXEC`, `SYSTEM`, `SHELL`, `RTD`, `INFO`, `IMAGE`, `_xlfn.IMAGE`), or external URI / UNC / external workbook references (`http://`, `https://`, `ftp://`, `file://`, `\\`, or any `[` remaining after setting aside well-formed in-workbook structured references such as `Table1[Amount]` / `Table1[[#This Row],[Amount]]` / `[@Amount]` and `[` inside properly paired double-quoted string literals when `INDIRECT` is not called; external links such as `[1]Sheet1!A1`, `[book.xlsx]Sheet1!A1`, external Table references such as `Book.xlsx!Table1[Amount]`, and any `[` inside single-quoted sheet/path references remain `CRITICAL`); OR
        2. It is a non-`=`, text-typed cell starting with `+`, `-`, or `@` that triggers `is_formula_injection` (such as `+cmd|...` or `@SUM(...)` injected as text).
      - When loading `.xlsx`, inspect the formula workbook (`data_only=False`) to detect dangerous formulas and load cached values (`data_only=True`) when present so benign formula cells yield their cached numeric/scalar results for statistical profiling (if no cached value was saved in the `.xlsx` for a benign formula cell, treat the un-cached formula cell as non-missing non-numeric text without raising `FORMULA_INJECTION` or `MISSING_VALUE`). Whole-cell Excel formula error literals—English (`#NULL!`, `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#NUM!`, `#N/A`, `#SPILL!`, `#CALC!`) and Portuguese CSV exports (`#N/D`, `#VALOR!`, `#NOME?`, `#NÚM!`, `#NULO!`, `#DESPEJAR!`)—are treated as missing values during type inference, profiling, and partial-duplicate key checks, emitting `MISSING_VALUE` (`LOW`) with the literal error token as `observed_value` instead of `(blank)`.
    - Neutralize all flagged `observed_value` strings by prepending a single quote `'` (e.g., `'=CMD|' /C calc'!A0`) so downstream UI tables and exports cannot execute formulas.
- **Rationale**:
  - Directly enforces OWASP CSV/Spreadsheet Formula Injection defense and Constitution Principle V while avoiding false positives on legitimate negative financial figures (`-125.00`) and standard Excel `=SUM(...)` / `=A2*B2` formulas.
- **Alternatives Considered**:
  - **Flagging every `=SUM(...)` in `.xlsx` as `FORMULA_INJECTION`**: Rejected because real financial `.xlsx` workbooks contain hundreds of subtotal/variance formulas that would flood the 1,000-anomaly cap with false positives.

---

## 4. Deterministic Statistical Auditing Engine Math (Benford's Law, IQR, Modified Z-Score, Duplicates)

- **Decision**:
  - **0. Per-Column Number Format Inference (CSV & XLSX Text Cells, amended 2026-12-24)**:
    - Each column's non-missing, non-formula text cells are parsed in a single consistent format—**point** (`1,234.56`) or **comma** (`1.234,56`)—inferred per column (`_decimal_marks`), with a file-level tie-breaker for ambiguous separator-only columns (`1.500` / `1,500` resolve to comma iff another column fits only comma and no column fits only point, else point). Thousands groups never start with zero (`[1-9]\d{0,2}`), `R$` joins `$ € £ ¥` (before or after the sign, with optional whitespace/NBSP and `R$ -` accounting zero), and scanning a column stops at the first cell fitting neither format.
  - **1. Benford's Law First-Digit Analysis (`FR-006`)**:
    - **Eligibility & Identifier/Sequential Suppression**: Header tokenization strips Unicode diacritics (NFKD) before matching. A numeric column is eligible (`eligible = True`) when ALL of the following hold:
      1. It contains at least `BENFORD_MIN_SAMPLE_SIZE = 30` finite positive values ($x > 0$).
      2. Its NFKD-normalized sanitized header tokens (`_header_tokens(column.name)`) do NOT intersect `IDENTIFIER_TOKENS` (English + Portuguese document tokens), `PARTY_TOKENS` (`account`, `conta`, `cpf`, `cnpj`, `codigo`, `cod`, `matricula`), or `TEMPORAL_TOKENS` (English + Portuguese date/period tokens) — unless the header is monetary (`MONETARY_TOKENS` including `PORTUGUESE_MONETARY_TOKENS`, and disjoint from `MONETARY_EXCLUSION_TOKENS`, per `specs/domain.md` §2.4).
      3. Its positive values are NOT an arithmetic sequence (e.g., `1000, 1001, 1002...` where consecutive steps $x_{i+1} - x_i$ in row order, or across sorted unique values when unique ratio $\ge 0.9$, are constant and non-zero).
      - Columns failing any of criteria (1)–(3) record `eligible: False`, `status: "INSUFFICIENT_SAMPLE_SIZE"`, `chi_square: None`, `p_value: None`, and `conforms: None` in `metadata_summary.benford_analyses` (no schema change to `BenfordColumnAnalysis.status` enum).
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
    - **Partial Duplicates (`DUPLICATE_PARTIAL`)**: Use caller-supplied `key_columns` if provided on `POST /api/v1/audits` (never dropped); otherwise deterministically select sanitized headers whose NFKD-normalized tokens (`_header_tokens(column.name)`) intersect `IDENTIFIER_TOKENS | PARTY_TOKENS` AND do NOT intersect `TEMPORAL_TOKENS` (English + Portuguese date/period tokens, per `specs/domain.md` §2.4), AND whose `inferred_type` is NOT `DATETIME`, `BOOLEAN`, or `EMPTY`, AND which do not hold fractional numeric values (`not _holds_fractions(column)`), dropping all inferred keys if every selected key intersects `PARTY_TOKENS` (`account`, `conta`, `cpf`, `cnpj`, `codigo`, `cod`, `matricula`; a header containing a party token is classified as party regardless of other tokens such as `numero_conta` or `account_no`), when `1 <= len(keys) < column_count`. Rows with non-null key values that collide on `key_columns` but are NOT exact full-row duplicates are flagged as `DUPLICATE_PARTIAL` (`severity="HIGH"`). (For `sample_data/demo_ledger_anomalies.csv`, inferred `key_columns_used` is `["invoice_id", "vendor_code"]`, excluding `invoice_date`.)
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
