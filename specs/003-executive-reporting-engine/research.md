# Phase 0 Research: Vertex AI Executive Financial Reporting, Highlighted Excel Export & Production Cloud Task Integration

**Feature**: `003-executive-reporting-engine`  
**Branch**: `feat/003-executive-reporting-export`  
**Date**: 2026-11-05  
**Status**: Complete (All clarifications and technical decisions resolved)

---

## 1. Vertex AI Structured Output, System Prompt Architecture & Deterministic Reconciliation (`FR-001`, `FR-007`)

- **Decision**:
  - **SDK & Model Configuration**:
    - Use the official `google-genai` SDK (`genai.Client(vertexai=True, project=settings.GCP_PROJECT_ID, location=settings.GCP_LOCATION)`) targeting **`gemini-4-hydrogen`** (`settings.VERTEX_MODEL_NAME = "gemini-4-hydrogen"`, `settings.GCP_LOCATION = "global"` — Gemini 4 Hydrogen is served from `global` and the `us`/`eu` multi-regions, not `us-central1`; `GCP_LOCATION` affects Vertex AI only, while Cloud Run and Cloud Tasks remain in `us-central1`).
    - Enforce bounded structured inference parameters: `temperature=0.0` (sent for backward compatibility with legacy models; Gemini 4 Hydrogen fixes `temperature` at `1.0`, so Python reconciliation and the numeral guard remain the deterministic source of truth), `top_p=0.95`, `max_output_tokens=8192` (preventing `MAX_TOKENS` truncation when `thinking_level=LOW` reasoning tokens combine with large structured JSON responses), `thinking_config=ThinkingConfig(thinking_level=ThinkingLevel.LOW)` for `gemini-4*` models (Gemini 4 always thinks—default `HIGH`—and rejects `thinking_budget` and `MINIMAL` with HTTP `400`; thinking tokens count toward `max_output_tokens`) while keeping `ThinkingConfig(thinking_budget=0)` for legacy `flash` models, `response_mime_type="application/json"`, and `response_schema=LLMExecutiveSynthesis` (a strict Pydantic v2 schema).
  - **Strict Separation of Math vs. Narrative (Constitutional Principle II)**:
    - Vertex AI NEVER receives raw spreadsheet rows and NEVER performs arithmetic counting or monetary summation.
    - Before invoking Vertex AI, `executive_report_service.py` deterministically computes:
      1. **Exact Anomaly & Severity Counts**: Extracted directly from `AuditJob.metadata_summary.total_detected_anomalies`, `anomaly_counts_by_severity` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`), and `anomaly_counts_by_type` across all 7 anomaly classes (`BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`).
      2. **Deterministic Financial Exposure (`total_calculated_financial_exposure`)**:
         - **Monetary Column Selection & Tie-Breaking**: Scan `metadata_summary.columns` in left-to-right column order and select the **first** column where `inferred_type == "NUMERIC"` whose lowercase header tokens (`_HEADER_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")`) intersect `MONETARY_TOKENS = {"amount", "total", "price", "cost", "balance", "payment", "usd", "eur", "gbp", "brl", "revenue", "expense", "debit", "credit", "net", "gross", "fee", "value", "claim"}` and do **not** intersect `MONETARY_EXCLUSION_TOKENS = {"id", "uuid", "code", "number", "num", "no", "sku", "email", "date", "time", "dt", "timestamp", "period", "year", "month", "day"}`. Entity/state modifier tokens (`invoice`, `inv`, `transaction`, `txn`, `ref`, `reference`, `account`, `po`, `due`, `posted`, `created`, `updated`) are permitted when paired with a monetary token so compound headers like `invoice_amount`, `amount_due`, `po_total`, and `posted_balance` qualify as monetary.
         - **Outlier-Driven Exposure Sum (Option b)**: Sum the absolute numeric magnitude (`abs(value)`) of persisted `OUTLIER_IQR` and `OUTLIER_MODIFIED_ZSCORE` findings where `finding.column_name == exposure_column`, **deduplicated by `row_index`** so a single row flagged by both Tukey's IQR and Modified Z-Score is counted once rather than double-counted (extracting the numeric value from `finding.details["value"]`, falling back to numeric parsing of `finding.observed_value`). Duplicate findings (`DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`) are row-level (`column_name = None`) and do not store cell amounts in `audit_job_anomalies`; they are synthesized in `key_patterns` and contribute to financial exposure only if the row is also flagged as a statistical outlier on `exposure_column`.
         - **Clean Audits vs. Non-Monetary Datasets**: If a monetary column is detected on a clean audit (`anomaly_count == 0` or zero outlier findings on `exposure_column`), `exposure_column` returns the detected column name (e.g., `"amount"`) and `total_calculated_financial_exposure` is `0.0`. `exposure_column` is `None` only when no column in `metadata_summary.columns` qualifies as monetary.
    - **Post-Inference Failsafe Reconciliation & Written-Precision Numeral Guard**:
      - Even though `LLMExecutiveSynthesis` constrains the model's JSON structure, the service layer constructs the final `ExecutiveReportResponse` by explicitly injecting the deterministic `total_calculated_financial_exposure`, `exposure_column`, `exposure_currency`, and `severity_breakdown` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW` from `metadata_summary.anomaly_counts_by_severity`) and filtering/reconciling `key_patterns` against anomaly classes actually present in `metadata_summary`. Hallucinated anomaly counts are structurally impossible in the persisted or returned payload.
      - **Written-Precision Prose Numeral Guard (`_validate_prose_numerals`)**: Every standalone, hyphen-compounded, or magnitude-suffixed (`K`, `M`, `B`, `MM`, `MN`, `BN`) numeral in the LLM prose is checked against the unrounded ground-truth audit figures at the precision written: figures written with 0 or 1 decimal place (`decimals <= 1`) must match a ground-truth figure within half a step (`0.5 * 10**-decimals`), whereas figures written with 2 or more decimal places (`decimals >= 2`) must match a ground-truth figure within one cent (`0.01`, rejecting 1-decimal rounding padded with a trailing zero such as `1,234.60` for `1,234.5678`). Exempt figures are integers `0..10`, `100`, standard Benford first-digit percentages (`30.1`, `17.6`, `12.5`, `9.7`, `7.9`, `6.7`, `5.8`, `5.1`, `4.6`), common remediation horizons (`14`, `24`, `30`, `48`, `60`, `72`, `90`), and exact numeric tokens from the filename, sheet name, or sanitized headers.
  - **Resilience, Exponential Backoff & Graceful Degradation (`FR-007`)**:
    - Each Vertex AI call is bounded by `VERTEX_TIMEOUT_SECONDS = 35.0` and retried up to `VERTEX_MAX_RETRIES = 3` times with exponential backoff (`0.5s`, `1.0s` + random jitter) on transient quota/availability errors (`429 ResourceExhausted`, `503 ServiceUnavailable`, timeout).
    - When `VERTEX_AI_ENABLED=False` (default in `ENV=local` and CI test suites without GCP credentials) or when all retry attempts fail, `build_deterministic_fallback_report(...)` deterministically synthesizes a complete, schema-valid `ExecutiveReportResponse` (`is_fallback=True`, `model_name="deterministic-fallback-v1"`) directly from `AuditJob.metadata_summary` and the persisted `Anomaly` findings.
- **Rationale**:
  - Guarantees 100% mathematical accuracy (`SC-002`), sub-8s latency (`SC-001`), zero cloud credential requirements during local `pytest` execution, and uninterrupted availability during Vertex AI quota spikes.
- **Alternatives Considered**:
  - **Passing raw CSV rows to the LLM to calculate financial exposure**: Rejected per Constitution (`AI Advisor ... MUST use Pydantic Structured Outputs to translate Pandas metrics into executive summaries (never performing raw math in the LLM)`).
  - **Failing the HTTP request with `502`/`503` when Vertex AI is throttled**: Rejected per `FR-007` and User Story 1 Acceptance Scenario 4, which require graceful degradation via deterministic fallback.

---

## 2. Idempotent Executive Report Caching & FinOps Rate Limiting (`FR-002`, `FR-004`)

- **Decision**:
  - **Endpoint Contract**: `GET /api/v1/audits/{job_id}/executive-report?force=false` (`operationId: getExecutiveReport`).
  - **Execution Order**:
    1. **Tenant Isolation Lookup (`FR-004`)**: Resolve the `AuditJob` via `get_audit_job_for_user(session, user, job_id, with_summary=True, with_report=True)`. Standard users (`is_demo = False`) match `AuditJob.user_id == user.id`; demo users (`is_demo = True`) match `AuditJob.user_id == user.id OR AuditJob.is_sample == True`. Missing or cross-tenant jobs raise `404 Not Found` (`AUDIT_JOB_NOT_FOUND`).
    2. **Completion Guard**: If `job.status != "COMPLETED"`, raise `409 Conflict` (`error_code = "AUDIT_JOB_NOT_COMPLETED"`, `detail = "Audit job has not completed processing yet."`).
    3. **Idempotent Cache Hit (`force == False` and `job.executive_report is not None`)**: Return `ExecutiveReportResponse.model_validate(job.executive_report)` immediately (`200 OK`) without consuming rate-limit tokens or invoking Vertex AI.
    4. **FinOps Rate Limit Check (`force == True` or `job.executive_report is None`)**: Enforce a sliding-window IP rate limit of `AUDIT_REPORT_RATE_LIMIT_PER_HOUR = 10` (`429 Too Many Requests`, `error_code = "AUDIT_REPORT_RATE_LIMITED"`, with `Retry-After` header) using `SlidingWindowRateLimiter` (consistent with `/auth/demo` and `/audits`).
    5. **Off-Loop Synthesis & Cache Persistence**: Generate the report inside `asyncio.to_thread` (guarded by a dedicated I/O semaphore `report_worker_slot()` with concurrency `2`, decoupled from the CPU-bound `worker_slot()`), persist `job.executive_report = report.model_dump(mode="json")` and `job.executive_report_generated_at = report.generated_at` in PostgreSQL, and return `200 OK`.
- **Rationale**:
  - Satisfies Clarification #1 and Clarification #4, keeps cached `GET` reads under `150ms` p95 (`SC-001`), and protects the `$5.00` GCP Billing Budget Alert (Constitution Principle VI) against `force=true` regeneration loops.
- **Alternatives Considered**:
  - **Rate-limiting cached `GET` reads (`force=false`)**: Rejected because refreshing the browser workspace or switching between tabs should never consume LLM quota or trigger `429` errors.

---

## 3. Styled Multi-Sheet OpenPyXL Workbook Engine & Source File Lifecycle (`FR-003`)

- **Decision**:
  - **Source Spreadsheet Lifecycle Adjustment in `audit_service.py`**:
    - In Feature 002, `process_audit_job` deleted `job.upload_key` immediately upon completion because no downstream feature needed the raw grid after statistical profiling.
    - For Feature 003, `process_audit_job` retains `job.upload_key` in `StorageProvider` when a job transitions to `COMPLETED` (and still deletes `job.upload_key` in the failure path when a job transitions to `FAILED`). In `ENV=production`, the GCS bucket's 30-day lifecycle policy automatically cleans up stored objects.
    - For the 2 preloaded demo sample audits (`is_sample = True`: `Q3_2026_Accounts_Payable_Ledger.xlsx` and `FY2026_Travel_Expense_Reimbursements.csv`), if `job.upload_key` is not present in `StorageProvider`, the export service reconstructs the deterministic source spreadsheet bytes in memory via `demo_seed.SAMPLE_AUDITS`.
  - **Export Artifact Caching (`export_key`)**:
    - Once generated for a `COMPLETED` `AuditJob`, the highlighted `.xlsx` workbook is saved in `StorageProvider` under `export_key(job.id)` (`f"{job.id}.export.xlsx"`) and its key is recorded in `AuditJob.export_storage_key`. Subsequent calls to `GET /api/v1/audits/{job_id}/export` reuse the cached `.xlsx` artifact directly from `StorageProvider` (regenerating transparently if the local temp file was evicted).
  - **Multi-Sheet Workbook Layout (`excel_exporter.py`)**:
    1. **Tab 1 — `Executive KPI Dashboard`**:
       - Executive header banner (`#0F172A` navy fill, bold white typography) with audit metadata (`Filename`, `Job ID`, `Source Format`, `Sheet Audited`, `Total Rows`, `Total Columns`, `Total Detected Anomalies`, `Completed At UTC`).
       - `Severity Breakdown` table (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW` exact counts from `metadata_summary.anomaly_counts_by_severity` with color-coded badges).
       - `Anomaly Class Summary` table across all 7 classes (`BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`).
       - `Benford's Law Conformity Summary` table (`Column`, `Eligible`, `Sample Size`, `Chi-Square`, `p-value`, `Critical Value`, `Status`).
       - `Executive Risk Synthesis` section displaying the cached `ExecutiveReport` (or deterministic synthesis summary, financial exposure, and top remediation actions).
    2. **Tab 2 — `Highlighted Audited Data`**:
       - Writes the sanitized headers in row 1 (`#1E293B` dark slate fill, bold white text) and all retained non-blank data rows starting at row 2. For `row_index_basis = 'PHYSICAL'` jobs, findings are matched against each retained data row's source physical row number so highlights land on the exact exported row even when blank rows in the source file are omitted from Sheet 2; for legacy `row_index_basis = 'DATA_ROW'` jobs, findings map via `excel_row = data_row_index + 1`.
       - **Strict Formula Injection Neutralization (`FR-003`, `SC-004`)**: Every header or cell flagged as `FORMULA_INJECTION` or starting with an unescaped executable formula prefix (`=`, `+`, `-`, `@` per Feature 002's sanitizer rules, including dangerous `.xlsx` formulas like `=HYPERLINK(...)` or `=WEBSERVICE(...)`) is neutralized with a leading single quote (`'`) and explicitly assigned `cell.data_type = "s"` (string) so Excel never evaluates it as a formula.
       - **Conditional Severity Styling & Precedence (`CRITICAL > HIGH > MEDIUM > LOW`)**:
         - `CRITICAL`: Fill `#FEE2E2` (light crimson), border `#DC2626` (red).
         - `HIGH`: Fill `#FFEDD5` (light orange), border `#EA580C` (orange).
         - `MEDIUM`: Fill `#FEF9C3` (light amber), border `#CA8A04` (amber).
         - `LOW`: Fill `#E0F2FE` (light sky blue), border `#0284C7` (blue).
       - Row-wide anomalies (`DUPLICATE_EXACT`, `DUPLICATE_PARTIAL` where `column_name` is `None` or across key columns) apply a subtle row highlight across the row's cells while preserving higher-severity fills on specific cells.
       - Column-wide anomalies (`BENFORD_VIOLATION` where `row_index is None`) highlight and attach an OpenPyXL `Comment` to the corresponding column header cell in row 1.
       - Cell-specific anomalies attach an OpenPyXL `Comment(text, author="Quantis Cloud Audit Engine")` to the target cell; when multiple anomalies target the same cell, their descriptions are concatenated in deterministic severity order and the highest-severity fill/border is applied.
    3. **Tab 3 — `Anomaly Findings Log`**:
       - Tabular audit workpaper of persisted `Anomaly` records (`Rank`, `Severity`, `Anomaly Type`, `Spreadsheet Row`, `Column Name`, `Observed Value`, `Expected / Threshold`) with auto-filter enabled (`ws.auto_filter.ref`) and frozen header panes (`ws.freeze_panes = "A2"`).
- **Rationale**:
  - Produces an immediately usable, auditor-grade `.xlsx` workpaper while neutralizing 100% of formula injection vectors (`SC-004`) and keeping memory bounded within `512 MiB` via `worker_slot()` + `asyncio.to_thread` (`SC-003`).
- **Alternatives Considered**:
  - **Highlighting only anomalous rows and omitting clean rows**: Rejected because User Story 2 explicitly requires anomalous rows and cells to be highlighted *directly in the spreadsheet grid* alongside surrounding ledger context.

---

## 4. Production Cloud Tasks OIDC Worker & 15-Minute GCS Signed URLs v4 (`FR-005`, `FR-006`)

- **Decision**:
  - **1. `StorageProvider` & 15-Minute GCS Signed URLs v4 (`storage_service.py`)**:
    - Extend `_KEY_PATTERN` to allow both `{uuid}.(csv|xlsx)` (`upload_key`) and `{uuid}.export.xlsx` (`export_key`).
    - Add `signed_download_url(self, key: str, *, download_filename: str, expires_seconds: int = 900) -> tuple[str, datetime] | None` to `StorageProvider`:
      - `LocalStorageProvider.signed_download_url(...)` returns `None`. `GET /api/v1/audits/{job_id}/export` streams the `.xlsx` bytes directly (`200 OK`, `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `Content-Disposition: attachment; filename="<stem>_audit_report.xlsx"`).
      - `GCSStorageProvider` implements `save`, `read`, `delete`, and `signed_download_url` using `google.cloud.storage` (wrapped in `asyncio.to_thread`), generating a V4 `GET` Signed URL with `expiration=timedelta(seconds=900)` (`15 minutes`) and `response_disposition=f'attachment; filename="{download_filename}"'`. `GET /api/v1/audits/{job_id}/export` returns `307 Temporary Redirect` with `Location: <signed_url>` and `X-Export-Expires-At: <ISO-8601 UTC>`.
  - **2. `TaskDispatcher` & OIDC Worker Endpoint (`task_dispatcher.py` + `POST /api/v1/internal/tasks/audit-jobs/{job_id}`)**:
    - Define a `TaskDispatcher` protocol with `LocalTaskDispatcher` (delegating to FastAPI `BackgroundTasks.add_task(process_audit_job, job.id)` when `ENV == "local"` or `CLOUD_TASKS_QUEUE_PATH` is unset) and `CloudTasksDispatcher` (dispatching an OIDC-authenticated HTTP `POST` task to `{CLOUD_TASKS_HANDLER_URL}/api/v1/internal/tasks/audit-jobs/{job.id}` in `ENV in {"staging", "production"}`).
    - Expose `POST /api/v1/internal/tasks/audit-jobs/{job_id}` (`operationId: executeAuditJobTask`):
      - Validates the `Authorization: Bearer <OIDC_TOKEN>` header using `google.oauth2.id_token.verify_oauth2_token` against `settings.CLOUD_TASKS_OIDC_AUDIENCE` and verifies `claims.get("email") == settings.CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL` and `claims.get("email_verified") is True`.
      - Missing, malformed, expired, or unauthorized OIDC tokens raise `401 Unauthorized` (`AUTH_TOKEN_INVALID`).
      - Invokes `await process_audit_job(job_id, raise_on_claim_error=True)` idempotently and returns `200 OK` with `MessageResponse(message="Audit job task processed.")`.
      - **Dispatch Failure vs. Worker Claim Failure Semantics**:
        - If `TaskDispatcher.dispatch_audit_job` fails during `POST /api/v1/audits` (e.g., Cloud Tasks refuses the task), `fail_undispatched_job` transitions the committed `AuditJob` to `status="FAILED"` (`error_message = "The audit could not be queued for processing. Upload the spreadsheet again later."`), deletes its temporary upload from `StorageProvider`, and returns `202 Accepted` with the `FAILED` `AuditJobResponse` (avoiding orphaned `PENDING` rows and preserving the `202` upload contract without adding `503`).
        - If the database is unreachable when `POST /api/v1/internal/tasks/audit-jobs/{job_id}` attempts to claim the `PENDING` job (`_claim`), `process_audit_job(..., raise_on_claim_error=True)` re-raises the exception so the worker endpoint emits an HTTP `500 Internal Server Error`, signaling Google Cloud Tasks to retry the delivery with exponential backoff while leaving the job `PENDING`.
      - **Startup vs. Per-Request Configuration Validation & Plain-Dict Task Payload**:
        - `GCSStorageProvider` and `CloudTasksDispatcher` validate required cloud settings (`GCS_UPLOAD_BUCKET`, `CLOUD_TASKS_QUEUE_PATH`, `CLOUD_TASKS_HANDLER_URL`, `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL`, `CLOUD_TASKS_OIDC_AUDIENCE`) lazily when constructed on request rather than during `Settings` initialization, allowing `ENV=staging`/`production` unit tests and unconfigured routes to boot without dummy cloud resource strings.
        - `CloudTasksDispatcher._create_task` passes a plain Python `dict` (`{"parent": ..., "task": {"http_request": ...}}`) accepted natively by GAPIC `CloudTasksClient.create_task` and imports `google.cloud.tasks_v2` lazily so Windows hosts with Smart App Control blocking `cygrpc` `.pyd` binaries can run the full test suite locally.
- **Rationale**:
  - Satisfies `FR-005`, `FR-006`, Clarification #2, and Clarification #3 while keeping `ENV=local` 100% self-contained with zero cloud dependencies required to run local development or `pytest`.
- **Alternatives Considered**:
  - **Shared static API key header for Cloud Tasks worker authentication**: Rejected in favor of cryptographically signed short-lived GCP Service Account OIDC JWT tokens per `gcp-infra-iam-spec` and Constitution Principle V (*Zero Hardcoded Secrets*).

---

## 5. Feature-Scoped Contract Test Isolation & Loopback Standards (`FR-008`, `FR-009`)

- **Decision**:
  - **Contract Test Isolation (`test_audits_openapi.py` vs. `test_executive_reporting_openapi.py`)**:
    - Following the exact precedent established in Feature 002 (where `test_auth_openapi.py` was scoped to `specs/001-auth-and-demo-session/contracts/openapi.yaml` so Feature 001 contract tests remained green while Feature 002 endpoints were being built), `backend/tests/contract/test_audits_openapi.py` will load `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml` and scope its operation/schema parity checks to the Feature 001 + Feature 002 slice, while `backend/tests/contract/test_executive_reporting_openapi.py` will validate the new Feature 003 endpoints (`GET /api/v1/audits/{job_id}/executive-report`, `GET /api/v1/audits/{job_id}/export`, `POST /api/v1/internal/tasks/audit-jobs/{job_id}`), schemas (`ExecutiveReportResponse`, etc.), and whole-API parity between `specs/003-executive-reporting-engine/contracts/openapi.yaml`, `specs/openapi.yaml`, and FastAPI's generated `/openapi.json`.
  - **Loopback Standard (`http://localhost:8000` vs. `127.0.0.1`)**:
    - All prose descriptions, OpenAPI `servers` entries, and `quickstart.md` `curl` commands use `http://localhost:8000`.
    - All automated tests (`pytest`, `httpx`), `.env.example` database/service hosts, and runtime loopback connections use `127.0.0.1` to prevent Windows IPv6 (`::1`) TCP SYN timeout delays.
- **Rationale**:
  - Preserves 100% green regression status across existing contract suites and guarantees fast (`~37s`) test suite execution on Windows and Linux CI alike.
