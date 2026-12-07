# Implementation Plan: Feature 005 — Operational Hardening, Serverless Lifecycle Maintenance & Production Export Delivery

**Branch**: `feat/005-operational-hardening-and-lifecycle` | **Date**: 2026-12-07 | **Spec**: [`spec.md`](spec.md)

## 1. Technical Context & Architecture

Feature 005 hardens the existing `quantis-api` (FastAPI / SQLAlchemy 2.0 Async / OpenPyXL / Pandas) and `quantis-web` (React 18 / TypeScript 5 / Vite) services without adding any new infrastructure dependencies or database tables.

### Key Architectural Decisions
1. **Serverless Maintenance via OIDC Endpoint (`POST /api/v1/internal/maintenance/sweep`)**:
   - Reuses `verify_cloud_tasks_oidc_token` from `backend/app/services/task_dispatcher.py` so Cloud Scheduler invokes the endpoint using the exact same OIDC service account and audience already provisioned for Cloud Tasks (zero new IAM roles or secrets).
   - Runs each cleanup step in `backend/app/services/maintenance_service.py` inside a clean async transaction and deletes orphaned storage files via `StorageProvider.delete` (never failing the whole sweep if a single file is already gone).
   - Local storage age sweep runs only when the active provider is `LocalStorageProvider` (`isinstance(storage, LocalStorageProvider)`), using `path.stat().st_mtime` so it is safe even with multiple local workers.
2. **Export Delivery Contract Evolution (`200 OK` JSON vs. Binary)**:
   - In `backend/app/api/v1/endpoints/audits.py`, when `export_audit_workbook_for_user` returns `SignedWorkbookUrl`, return `JSONResponse` (or `AuditExportSignedUrlResponse`) with status `200` and body `{"download_url": ..., "expires_at": ..., "filename": ...}` instead of `307`.
   - `frontend/src/services/auditApi.ts` checks `response.headers.get("content-type")?.includes("application/json")`. When JSON, it parses `AuditExportSignedUrlResponse` and triggers a direct anchor download (`a.href = payload.download_url; a.download = payload.filename; a.click()`) without a second `fetch()`.
3. **Sync Batch Slot Timeout**:
   - `report_worker_slot()` in `backend/app/services/executive_report_service.py` (or a new optional `timeout: float | None = None` parameter on `report_worker_slot`) wraps `await asyncio.wait_for(sem.acquire(), timeout=timeout)`.
   - `create_batch_evaluation` passes `timeout=settings.SYNC_BATCH_SLOT_TIMEOUT_SECONDS` for `sync=true` and maps `TimeoutError` to `AuthError(ErrorCode.BATCH_EVALUATION_RATE_LIMITED, ..., status_code=429, headers={"Retry-After": "5"})` before inserting any DB row.
4. **Feature 002 Engine Hardening**:
   - **Empty `<v></v>` cached formula cells**: Inspect the worksheet XML inside the `.xlsx` ZIP archive (lightweight `xml.etree.ElementTree.iterparse` over `xl/worksheets/sheet*.xml` to collect `(row, col)` coordinates where a `<c>` element has both `<f>` and an empty `<v/>` / `<v></v>`), and map those benign formula cells to `None` instead of uncached formula text.
   - **Benford near-arithmetic suppression**: In `backend/app/services/audit_engine.py`, add `"voucher"`, `"check"`, `"seq"`, `"line"` to `IDENTIFIER_TOKENS`, and extend `_is_arithmetic_sequence` so sorted unique positive values (with `unique_ratio >= 0.9` and `len >= 30`) where `>= 95%` of consecutive positive steps equal the modal step are suppressed.
   - **Formula injection precision**: In `backend/app/services/file_validator.py`, strip quoted string literals (`"..."`) from `.xlsx` formulas before checking command words (`cmd`, `powershell`, `msexe`, `sh`), require DDE/execution syntax (`|` or `!` with program/topic, or leading command prefix) for command words, and add `REGISTER` and `IMAGE` / `_xlfn.IMAGE` to dangerous functions.
   - **Physical row cap**: Add `MAX_PHYSICAL_ROWS_STANDARD = 250_000` and `MAX_PHYSICAL_ROWS_DEMO = 62_500` in `file_validator.py` / `audit_engine.py`, counting every iterated physical row (including blank/styled rows) in both CSV and XLSX readers.
5. **CI Verification Gates**:
   - `test_cloud_tasks_and_gcs.py`: Add `test_real_create_task_request_protobuf_for_audit_and_batch` using `pytest.importorskip("google.cloud.tasks_v2")`.
   - `test_migration_safety.py`: Run Alembic offline SQL generation (`alembic.command.upgrade(cfg, "0004_tx_batch_evaluations:head", sql=True)`) and assert no unannotated destructive DDL statements exist; include unit tests for the SQL checker itself.

## 2. Constitution Check (v1.1.0)

| Principle | Compliance | Notes |
| :--- | :---: | :--- |
| **I. Strict English & Static Analysis** | PASS | All code, schemas, tests, and docs in English; `ruff`, `mypy`, `eslint`, `tsc` gates preserved. |
| **II. Contract-First SDD** | PASS | `specs/domain.md`, `specs/openapi.yaml`, and `specs/005-operational-hardening-and-lifecycle/contracts/openapi.yaml` updated prior to code. |
| **III. Red-Green-Refactor TDD** | PASS | Every phase in `tasks.md` authors failing tests before implementation. |
| **IV. AI Role Separation** | PASS | `agy` authors specs/tasks; `claude` implements code and tests. |
| **V. Security by Design** | PASS | Maintenance endpoint OIDC-verified; export JSON signed URL eliminates cross-origin `Authorization` leakage; formula injection detection tightened without weakening DDE/remote-fetch blocks. |
| **VI. GCP FinOps (< $10/mo)** | PASS | Zero new paid resources; Cloud Scheduler stays within 3 free jobs/month; Neon Free Tier growth bounded by automated pruning. |

## 3. Target File Layout

### Backend (`backend/`)
- `app/core/config.py` — Add maintenance & slot-timeout settings.
- `app/schemas/audit.py` — Add `AuditExportSignedUrlResponse`.
- `app/schemas/maintenance.py` — Add `MaintenanceSweepResponse`.
- `app/services/maintenance_service.py` — New service implementing `run_maintenance_sweep`.
- `app/services/executive_report_service.py` — Add optional `timeout` to `report_worker_slot`.
- `app/services/batch_anomaly_service.py` — Apply `SYNC_BATCH_SLOT_TIMEOUT_SECONDS` on `sync=true` before row insertion.
- `app/services/file_validator.py` — Command-word string-literal stripping, `REGISTER`/`IMAGE`/`_xlfn.IMAGE` blocking, physical row cap constants.
- `app/services/audit_engine.py` — Empty `<v></v>` cached formula handling, Benford `>= 95%` modal step suppression + new ID tokens, physical row cap enforcement.
- `app/api/v1/endpoints/audits.py` — Return `200 OK` `AuditExportSignedUrlResponse` when `SignedWorkbookUrl` is produced.
- `app/api/v1/endpoints/maintenance.py` — New OIDC-protected `POST /api/v1/internal/maintenance/sweep` endpoint.
- `app/api/v1/router.py` — Mount `maintenance.router`.
- `tests/contract/test_operational_hardening_openapi.py` — Whole-API 19-operation parity & `/maintenance/sweep` + `/export` JSON contract tests (update `test_executive_reporting_openapi.py` & `test_batch_anomaly_openapi.py` subset assertions as needed).
- `tests/unit/test_maintenance_service.py` — DB-free local storage sweep & threshold logic tests.
- `tests/integration/test_maintenance_endpoints.py` — Full DB + OIDC integration tests for all 5 sweep actions & idempotency.
- `tests/unit/test_cloud_tasks_and_gcs.py` — Add `importorskip("google.cloud.tasks_v2")` real `CreateTaskRequest` protobuf test.
- `tests/unit/test_migration_safety.py` — Expand-and-Contract Alembic SQL safety checker & tests.
- `tests/unit/test_audit_engine.py`, `tests/unit/test_file_validator.py`, `tests/integration/test_reporting_and_export_endpoints.py`, `tests/integration/test_batch_endpoints.py` — Targeted TDD tests for hardening, JSON export, and sync slot timeout.

### Frontend (`frontend/`)
- `src/types/audit.ts` — Add `AuditExportSignedUrlResponse`.
- `src/services/auditApi.ts` — Handle `200 OK` JSON signed URL download alongside local binary stream.
- `src/components/BatchAnomalyPanel.tsx` — Default background mode (`sync=false`) to checked.
- `tests/auditApi.test.ts` & `tests/WorkspaceBatchAnomalyFlow.test.tsx` — Update/add Vitest coverage.

### Cloud Scheduler Provisioning (Production Runbook)
- One GCP Cloud Scheduler job (within the 3-job Free Tier) invoking `POST https://<quantis-api-url>/api/v1/internal/maintenance/sweep` every hour (`0 * * * *`) with OIDC token (`--oidc-service-account-email=<CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL>`, `--oidc-token-audience=<CLOUD_TASKS_OIDC_AUDIENCE>`).
