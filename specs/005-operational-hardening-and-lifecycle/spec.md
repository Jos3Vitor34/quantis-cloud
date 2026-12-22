# Feature Specification: Operational Hardening, Serverless Lifecycle Maintenance & Production Export Delivery

**Feature Branch**: `feat/005-operational-hardening-and-lifecycle`  
**Created**: 2026-12-07  
**Status**: Ready for Implementation  
**Constitution Version**: `1.1.0` (Webhooks/`WebhookLog` retired; Expand-and-Contract migrations & Cloud Scheduler maintenance ratified)

## 1. Context & Goals

Features `001`–`004` delivered the complete Quantis Cloud product surface (authentication & 1-click demo, deterministic spreadsheet auditing, Vertex AI executive reporting & highlighted Excel export, CI/CD & batch anomaly detection). Operational reviews (`CLAUDE.md` §8) surfaced seven production-readiness and lifecycle gaps that do not introduce new user-facing product modules, but are required to keep Cloud Run, Neon Free Tier, and the spreadsheet auditing engine bounded, reliable, and safe across deployments:

1. **Stranded Job/Batch Recovery & Local Storage Sweeping**: Recover `AuditJob` (`PENDING`/`PROCESSING`) and `TransactionBatchEvaluation` (`QUEUED`/`RUNNING`) rows left stranded by container crashes or exhausted Cloud Tasks retries, and sweep expired local upload/export/staging files (`ENV=local`).
2. **Database Lifecycle Pruning (Neon Free Tier)**: Periodically delete expired demo users (`is_demo = true`, cascading their child rows) and stale `RefreshToken` rows so Neon storage stays bounded.
3. **Synchronous Batch Timeout Protection**: Prevent duplicate batch submissions during Vertex AI outages by defaulting `BatchAnomalyPanel` to background execution (`sync=false`) and bounding `report_worker_slot()` wait time for `sync=true` callers.
4. **Real Cloud Tasks Protobuf Verification in Linux CI**: Build and validate real `google.cloud.tasks_v2.CreateTaskRequest` objects in CI (`pytest.importorskip("google.cloud.tasks_v2")`) so production task payloads are verified against the real SDK schema.
5. **CORS-Free Production Export Delivery**: Replace the cross-origin `307 Temporary Redirect` on `GET /api/v1/audits/{job_id}/export` in production/staging with a `200 OK` JSON `AuditExportSignedUrlResponse` (`{download_url, expires_at, filename}`), eliminating `Origin: null`, bucket CORS requirements, and cross-origin `Authorization` header leakage.
6. **Feature 002 Spreadsheet Engine Hardening (4 Deferred Items)**: Close the four Phase 6 hardening items deferred from Feature 002 (empty `<v></v>` cached formula cells, near-arithmetic Benford sequence suppression & extra ID tokens, command-word false positives & `IMAGE`/`REGISTER` formula blocking, and physical row caps for blank/styled filler rows).
7. **Expand-and-Contract Migration Safety Gate**: Automatically fail CI if any new Alembic migration (`0005` onward) emits destructive DDL that could break the live previous Cloud Run revision during `cd.yml` pre-traffic migrations.

## 2. User Stories & Acceptance Criteria

### US1 — Serverless Lifecycle Maintenance Sweep (Priority: P1)
As a platform operator, I want a single OIDC-authenticated maintenance endpoint (`POST /api/v1/internal/maintenance/sweep`) that Cloud Scheduler invokes hourly/daily within the GCP Free Tier so stranded jobs/batches are recovered and Neon/tmpfs storage never grows unbounded.

**Acceptance Scenarios**:
1. **Unauthenticated / Forged OIDC**: Calling `POST /api/v1/internal/maintenance/sweep` without a valid Cloud Tasks/Scheduler OIDC Bearer token returns `401 AUTH_TOKEN_INVALID`.
2. **Stranded AuditJob Recovery**: Any `AuditJob` with `status IN ('PENDING', 'PROCESSING')` and `updated_at < now_utc - STALE_AUDIT_JOB_TIMEOUT_MINUTES` (default `30`) is atomically updated to `status = 'FAILED'`, `completed_at = now_utc`, `error_message = "Audit job timed out and was marked failed by system recovery."`, and its source upload file (if present) is deleted. Active jobs newer than the threshold and `COMPLETED`/`FAILED` jobs are untouched.
3. **Stranded Batch Recovery**: Any `TransactionBatchEvaluation` with `status IN ('QUEUED', 'RUNNING')` and `updated_at < now_utc - STALE_BATCH_EVALUATION_TIMEOUT_MINUTES` (default `15`) is atomically updated to `status = 'FAILED'`, `completed_at = now_utc`, `error_message = "Batch evaluation timed out and was marked failed by system recovery."`, and its `{batch_id}.batch.json` payload (if present) is deleted.
4. **Expired Demo User Pruning**: Any `User` with `is_demo = true` and `created_at < now_utc - DEMO_USER_RETENTION_HOURS` (default `2`) is deleted (cascading `refresh_tokens`, `audit_jobs`, `anomalies`, `transaction_batch_evaluations`, `flagged_transaction_anomalies`). Standard users (`is_demo = false`), active demo users (`< 2h`), and shared sample rows (`user_id IS NULL`) are never deleted.
5. **Stale Refresh Token Pruning**: Any `RefreshToken` where `expires_at < now_utc - REFRESH_TOKEN_RETENTION_DAYS` or `revoked_at < now_utc - REFRESH_TOKEN_RETENTION_DAYS` (default `7`) is deleted. Active or recently revoked tokens are retained.
6. **Local Storage Sweep (`ENV=local`)**: Files in `LOCAL_UPLOAD_DIR` matching `*.part` older than `1` hour, or upload/export/batch artifacts older than `LOCAL_STORAGE_RETENTION_HOURS` (default `24`), are deleted. In GCS mode (`ENV=production`/`ENV=staging`), `deleted_local_files` is `0` (GCS 30-day lifecycle handles bucket objects).
7. **Idempotency**: Running the sweep twice back-to-back returns `0` for every counter on the second run and mutates nothing.
8. **Terminal-State Immutability & Race Safety (First Terminal State Wins; amended 2026-12-22)**:
   - Once an `AuditJob` or `TransactionBatchEvaluation` reaches `COMPLETED` or `FAILED`, that terminal state MUST NOT be overwritten by a late worker, maintenance sweep, or dispatch-failure handler.
   - Worker `_complete` and `_fail` MUST guard their writes with `status = 'PROCESSING'` (`AuditJob`) / `status = 'RUNNING'` (`TransactionBatchEvaluation`). `_complete` MUST execute its conditional `UPDATE ... RETURNING id` before inserting child findings; if zero rows match (already recovered to `FAILED` by the sweep or deleted by expired demo-user pruning), zero child rows are stored, the worker logs and returns cleanly, and any leftover upload/payload file is removed.
   - If an audit worker fails or is cancelled after `_complete` has already committed (so `_fail` matches zero rows), or if the persisted job status cannot be read during cleanup, the worker MUST retain the source upload file (`{job_id}.{csv|xlsx}`) so a `COMPLETED` job never loses its export source grid. The worker deletes the upload only when it won the `PROCESSING -> FAILED` transition, when `_complete` lost its transition, or when the persisted row is confirmed `FAILED` or deleted.
   - `fail_undispatched_job` and `fail_undispatched_batch` MUST guard their writes with `status = 'PENDING'` / `status = 'QUEUED'` (covering lost Cloud Tasks responses where the task was created and already claimed or completed by a worker). If zero rows match, they MUST NOT mutate the row or delete its stored upload/payload file, and MUST return the current persisted row as-is.
9. **Standard-Account Data Retention & Bounded Storage (added 2026-12-22)**:
   - After pruning expired demo users, the sweep prunes terminal (`status IN ('COMPLETED', 'FAILED')`), non-sample (`is_sample = false`) `AuditJob` and `TransactionBatchEvaluation` rows owned by standard users (`users.is_demo = false`) in exact sequence for each table:
     1. **Age cutoff**: delete rows where `created_at < now_utc - STANDARD_DATA_RETENTION_DAYS` (default `30` days, `ge=1`).
     2. **Per-account cap**: for each standard user (`users.is_demo = false`), keep at most the newest `MAX_AUDIT_JOBS_PER_USER` (default `25`, `ge=1`) surviving audit jobs and `MAX_BATCH_EVALUATIONS_PER_USER` (default `25`, `ge=1`) surviving batch evaluations ordered by `created_at DESC, id DESC`, deleting older overflow.
     3. **Global cap**: across all standard users (`users.is_demo = false`), keep at most the newest `MAX_STANDARD_AUDIT_JOBS_TOTAL` (default `200`, `ge=1`) surviving audit jobs and `MAX_STANDARD_BATCH_EVALUATIONS_TOTAL` (default `200`, `ge=1`) surviving batch evaluations ordered by `created_at DESC, id DESC`, deleting the oldest rows first.
   - Standard `User` accounts (`is_demo = false`), shared samples (`is_sample = true`), active demo user rows (`users.is_demo = true`), and in-flight jobs/batches (`PENDING`/`PROCESSING`/`QUEUED`/`RUNNING`) are never deleted by this step.
   - Deleted rows cascade to `anomalies` and `flagged_transaction_anomalies` via `ON DELETE CASCADE`, and their total counts are returned in `MaintenanceSweepResponse.deleted_audit_jobs` and `MaintenanceSweepResponse.deleted_batch_evaluations`. Storage objects are left to the 30-day GCS bucket lifecycle (`ENV=production`) and 24-hour local sweep (`ENV=local`).

### US2 — Production Export Delivery via JSON Signed URL (Priority: P1)
As a financial analyst in production, I want clicking "Export Highlighted Excel" to download the `.xlsx` workbook reliably in every browser without failing on cross-origin `307` redirects, `Origin: null`, or missing GCS bucket CORS headers.

**Acceptance Scenarios**:
1. **Production/Staging API Response**: When `StorageProvider.signed_download_url(...)` returns a signed URL, `GET /api/v1/audits/{job_id}/export` returns `200 OK` with `Content-Type: application/json` and body `{"download_url": "<signed_url>", "expires_at": "<iso8601_utc_Z>", "filename": "<sanitized_stem>_audit_report.xlsx"}`. It no longer returns `307`.
2. **Local API Response**: When `StorageProvider.signed_download_url(...)` returns `None` (`LocalStorageProvider`), `GET /api/v1/audits/{job_id}/export` continues returning `200 OK` with `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` and `Content-Disposition: attachment; filename="..."`.
3. **Frontend Download Handling**: `downloadAuditExport` in `frontend/src/services/auditApi.ts` inspects the `200 OK` response `Content-Type`:
   - If `application/json`, parses `AuditExportSignedUrlResponse` and triggers a direct browser download via an anchor element pointing to `download_url` (no second `fetch`, no `Authorization` header sent to GCS, no CORS required).
   - If `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` (or binary), preserves the existing Blob download flow.
4. **Tenant Isolation & Status Guards**: `401`, `404 AUDIT_JOB_NOT_FOUND`, and `409 AUDIT_JOB_NOT_COMPLETED` remain unchanged.

### US3 — Synchronous Batch Timeout Protection (Priority: P1)
As a financial analyst submitting a transaction batch during a Vertex AI outage, I want the UI to default to asynchronous background evaluation and want synchronous API callers to fail fast rather than exceeding the 150s browser timeout and creating duplicate submissions.

**Acceptance Scenarios**:
1. **Frontend Default**: `BatchAnomalyPanel.tsx` initializes the "Evaluate in the background" checkbox as checked (`sync=false` by default). Users may still uncheck it to request synchronous evaluation (`sync=true`).
2. **Backend Slot Acquisition Timeout**: In `create_batch_evaluation` (`sync=true`), acquiring `report_worker_slot()` MUST use `asyncio.wait_for(..., timeout=settings.SYNC_BATCH_SLOT_TIMEOUT_SECONDS)` (default `15.0` seconds). If the slot is still saturated after the timeout, the endpoint fails fast with `429 Too Many Requests` (`BATCH_EVALUATION_RATE_LIMITED`, `Retry-After: 5`, detail `"Batch evaluation workers are currently busy. Please retry or submit with sync=false."`) without persisting a duplicate batch row.

### US4 — Feature 002 Spreadsheet Engine Hardening (Priority: P2)
As a financial auditor uploading real-world ERP spreadsheets, I want the statistical engine to avoid false positives on benign formulas and filtered ID sequences, block remote-fetch formulas, and cap CPU on sparse/styled filler workbooks.

**Acceptance Scenarios**:
1. **Empty Cached Formula Values (`<v></v>`)**: In `.xlsx` files, a benign formula cell whose XML contains an explicit empty cached value (`<v></v>`, e.g., `=IF(cond, value, "")`) is parsed as missing (`None` / `MISSING_VALUE`) rather than as an uncached formula string that forces a numeric column to become `CATEGORICAL`.
2. **Near-Arithmetic Benford Suppression & ID Tokens**: `IDENTIFIER_TOKENS` includes `"voucher"`, `"check"`, `"seq"`, and `"line"`. In addition to exact constant steps, a numeric column with unique ratio `>= 0.9` and `>= 30` positive values where `>= 95%` of consecutive differences across sorted unique values equal the positive modal step is suppressed as an arithmetic sequence (`eligible = false`, `status = "INSUFFICIENT_SAMPLE_SIZE"`).
3. **Command-Word Context & `IMAGE`/`REGISTER` Blocking**: Command words (`cmd`, `powershell`, `msexe`, `sh`) in `.xlsx` formulas are flagged as `FORMULA_INJECTION` only in DDE/execution contexts (paired with `|`/`!` or immediately following a formula prefix), NOT when appearing inside quoted string literals of benign formulas such as `=VLOOKUP("cmd", A:B, 2)`. Conversely, `=REGISTER(...)`, `=IMAGE(...)`, and `=_xlfn.IMAGE(...)` are always flagged as `CRITICAL` `FORMULA_INJECTION`.
4. **Physical Row Cap**: Both `.csv` and `.xlsx` ingestion enforce a physical row cap (`MAX_PHYSICAL_ROWS_STANDARD = 250_000` for standard users; `MAX_PHYSICAL_ROWS_DEMO = 62_500` for demo users) counting blank/styled rows as well as data rows. Exceeding the physical row cap rejects synchronously (`422 AUDIT_FILE_INVALID`) or fails the job cleanly (`status = 'FAILED'`) with a user-safe message.

### US5 — CI Guardrails: Real Cloud Tasks Protobuf & Migration Backward-Compatibility (Priority: P2)
As a maintainer deploying via `cd.yml`, I want CI on Linux to verify both the real Google Cloud Tasks protobuf payload and Expand-and-Contract Alembic migration safety before any code reaches `main`.

**Acceptance Scenarios**:
1. **Real `CreateTaskRequest` Test**: `tests/unit/test_cloud_tasks_and_gcs.py` includes a test guarded by `tasks_v2 = pytest.importorskip("google.cloud.tasks_v2")` that constructs `tasks_v2.CreateTaskRequest(parent=..., task=...)` from the exact request dict produced by `CloudTasksDispatcher` for both audit jobs and batch evaluations. It executes on Linux CI (where `cygrpc` loads) and skips cleanly on Windows hosts where Smart App Control blocks `cygrpc`.
2. **Migration Safety Test**: `tests/unit/test_migration_safety.py` inspects the SQL generated by `alembic upgrade 0004_tx_batch_evaluations:head --sql` (covering every migration after `0004_tx_batch_evaluations`) and fails if destructive DDL (`DROP TABLE`, `DROP COLUMN`, `RENAME COLUMN`, `RENAME TO`, `ALTER COLUMN ... TYPE`, or `ALTER COLUMN ... SET NOT NULL` without a default) appears unless the migration file explicitly contains `# migration-safety: allow-contract`. Unit tests also verify the detector catches synthetic destructive migrations and accepts safe expand-only or annotated migrations.

## 3. Functional & Non-Functional Requirements

- **FR-001**: `POST /api/v1/internal/maintenance/sweep` MUST require `verify_cloud_tasks_oidc_token` and return `MaintenanceSweepResponse`.
- **FR-002**: Maintenance timeouts and retention windows MUST be configurable via `Settings` with safe defaults (`STALE_AUDIT_JOB_TIMEOUT_MINUTES=30`, `STALE_BATCH_EVALUATION_TIMEOUT_MINUTES=15`, `DEMO_USER_RETENTION_HOURS=2`, `REFRESH_TOKEN_RETENTION_DAYS=7`, `LOCAL_STORAGE_RETENTION_HOURS=24`, `SYNC_BATCH_SLOT_TIMEOUT_SECONDS=15.0`, plus standard-account retention settings added 2026-12-22: `STANDARD_DATA_RETENTION_DAYS=30`, `MAX_AUDIT_JOBS_PER_USER=25`, `MAX_BATCH_EVALUATIONS_PER_USER=25`, `MAX_STANDARD_AUDIT_JOBS_TOTAL=200`, `MAX_STANDARD_BATCH_EVALUATIONS_TOTAL=200`, each `ge=1`).
- **FR-003**: `GET /api/v1/audits/{job_id}/export` MUST return `200 OK` JSON (`AuditExportSignedUrlResponse`) when `StorageProvider.signed_download_url` returns a URL, and `200 OK` binary `.xlsx` stream when it returns `None`.
- **FR-004**: Zero new GCP billable services. Cloud Scheduler (<= 3 jobs) stays strictly within the GCP Free Tier ($0/month).
- **FR-005**: No database schema migration is required by Feature 005 or the 2026-12-22 standard-account retention amendment (all queries use existing indexed columns: `users.is_demo`, `users.created_at`, `refresh_tokens.expires_at`, `refresh_tokens.revoked_at`, `audit_jobs.is_sample`, `audit_jobs.status`, `audit_jobs.user_id`, `audit_jobs.created_at`, `audit_jobs.updated_at`, `transaction_batch_evaluations.is_sample`, `transaction_batch_evaluations.status`, `transaction_batch_evaluations.user_id`, `transaction_batch_evaluations.created_at`, `transaction_batch_evaluations.updated_at`).
- **FR-006**: OpenAPI 3.1 parity MUST hold across all 19 operations and 18 `ErrorCode` values.
- **FR-007 (Registration Retention Disclosure, added 2026-12-22)**: The frontend registration screen MUST clearly disclose the standard-account data retention window (`30` days) and limits (`25` audits and `25` transaction batches per account, plus oldest-first pruning when global platform capacity is reached) in both English (`frontend/src/i18n/en.ts`) and Portuguese (`frontend/src/i18n/ptBR.ts`).
