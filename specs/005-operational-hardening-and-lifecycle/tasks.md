# Tasks: Feature 005 — Operational Hardening, Serverless Lifecycle Maintenance & Production Export Delivery

**Input**: Design documents from `specs/005-operational-hardening-and-lifecycle/` (`spec.md`, `plan.md`, `research.md`, `quickstart.md`, `contracts/openapi.yaml`) and canonical `specs/domain.md` & `specs/openapi.yaml`.  
**Prerequisites**: Features `001`–`004` complete; Constitution `v1.1.0` ratified (Webhooks/`WebhookLog` retired).  
**Tests**: Strict Red-Green-Refactor TDD is **NON-NEGOTIABLE** (Constitution Principle III). Write failing tests first, confirm Red, then implement minimal Green code.

## Phase 1: Foundational Configuration & Schemas

- [x] T001 Add Feature 005 operational settings to `backend/app/core/config.py` and `.env.example` (`STALE_AUDIT_JOB_TIMEOUT_MINUTES=30`, `STALE_BATCH_EVALUATION_TIMEOUT_MINUTES=15`, `DEMO_USER_RETENTION_HOURS=2`, `REFRESH_TOKEN_RETENTION_DAYS=7`, `LOCAL_STORAGE_RETENTION_HOURS=24`, `SYNC_BATCH_SLOT_TIMEOUT_SECONDS=15.0`, all strictly positive) and update `backend/tests/unit/test_config.py`.
- [x] T002 [P] Add Pydantic v2 `AuditExportSignedUrlResponse` (`download_url`, `expires_at`, `filename`) to `backend/app/schemas/audit.py` and `MaintenanceSweepResponse` (`recovered_audit_jobs`, `recovered_batch_evaluations`, `deleted_demo_users`, `deleted_refresh_tokens`, `deleted_local_files`, `executed_at`) to `backend/app/schemas/maintenance.py` with strict schema parity unit tests.
- [x] T003 [P] Add TypeScript `AuditExportSignedUrlResponse` interface to `frontend/src/types/audit.ts` mirroring `specs/openapi.yaml`.

---

## Phase 2: US1 — Serverless Lifecycle Maintenance Sweep (P1)

- [x] T004 [US1] Write failing unit tests in `backend/tests/unit/test_maintenance_service.py` (DB-free) covering `LocalStorageProvider` age-based sweep (`*.part` > 1h, artifacts > `LOCAL_STORAGE_RETENTION_HOURS`, fresh files preserved, non-local providers returning `0`).
- [x] T005 [US1] Write failing integration tests in `backend/tests/integration/test_maintenance_endpoints.py` covering OIDC auth rejection (`401 AUTH_TOKEN_INVALID`), stranded `AuditJob` recovery (`PENDING`/`PROCESSING` > cutoff -> `FAILED` + upload deleted; fresh/completed untouched), stranded `TransactionBatchEvaluation` recovery (`QUEUED`/`RUNNING` > cutoff -> `FAILED` + `.batch.json` deleted), expired demo user pruning (`is_demo=true` > 2h cascaded; standard users, fresh demo users, and `is_sample=true` rows preserved), stale `RefreshToken` pruning (> 7d expired or revoked; active preserved), and idempotency on back-to-back calls.
- [x] T006 [US1] Implement `run_maintenance_sweep` in `backend/app/services/maintenance_service.py` to turn T004 and T005 Green.
- [x] T007 [US1] Implement `POST /api/v1/internal/maintenance/sweep` (`runMaintenanceSweep`, OIDC-protected via `verify_cloud_tasks_oidc_token`) in `backend/app/api/v1/endpoints/maintenance.py` and mount it in `backend/app/api/v1/router.py`.

---

## Phase 3: US2 — Production Export Delivery via JSON Signed URL (P1)

- [x] T008 [US2] Update/add failing backend integration tests in `backend/tests/integration/test_reporting_and_export_endpoints.py` verifying that `SigningStorage` returns `200 OK` with `application/json` (`AuditExportSignedUrlResponse`: `{download_url, expires_at, filename}`) instead of `307`, while `LocalStorageProvider` continues streaming `200 OK` binary `.xlsx` with `Content-Disposition`, and BOLA `404` / `409` guards remain intact.
- [x] T009 [US2] Update `exportAuditWorkbook` in `backend/app/api/v1/endpoints/audits.py` to return `200 OK` `AuditExportSignedUrlResponse` when `export_audit_workbook_for_user` returns `SignedWorkbookUrl` (removing `307` redirect logic).
- [x] T010 [US2] Write failing frontend unit tests in `frontend/tests/auditApi.test.ts` verifying `downloadAuditExport` handles both `application/json` (`AuditExportSignedUrlResponse` -> direct anchor download with `download_url` and `filename`, no second `fetch`) and binary `.xlsx` Blob streaming.
- [x] T011 [US2] Update `downloadAuditExport` in `frontend/src/services/auditApi.ts` to support `200 OK` JSON signed URL responses alongside binary streaming and turn T010 Green.

---

## Phase 4: US3 — Synchronous Batch Timeout Protection (P1)

- [x] T012 [US3] Write failing backend unit/integration tests in `backend/tests/integration/test_batch_endpoints.py` verifying that when all `report_worker_slot()` permits are held beyond `SYNC_BATCH_SLOT_TIMEOUT_SECONDS`, `POST /api/v1/batches` with `sync=true` returns `429 BATCH_EVALUATION_RATE_LIMITED` with `Retry-After: 5` and persists zero new batch rows.
- [x] T013 [US3] Add optional `timeout: float | None = None` to `report_worker_slot()` in `backend/app/services/executive_report_service.py` and enforce `settings.SYNC_BATCH_SLOT_TIMEOUT_SECONDS` in `create_batch_evaluation` (`backend/app/services/batch_anomaly_service.py`) before committing a row for `sync=true` calls.
- [x] T014 [US3] Update failing frontend tests in `frontend/tests/WorkspaceBatchAnomalyFlow.test.tsx` and update `frontend/src/components/BatchAnomalyPanel.tsx` so "Evaluate in the background" (`sync=false`) is checked by default while remaining toggleable.

---

## Phase 5: US4 — Feature 002 Spreadsheet Engine Hardening (P2)

- [x] T015 [US4] Write failing unit tests in `backend/tests/unit/test_file_validator.py` and `backend/tests/unit/test_audit_engine.py` covering all 4 deferred Feature 002 hardening items:
  1. `.xlsx` benign formula cells with explicit empty `<v></v>` (e.g., `=IF(A2>0, A2, "")`) parsed as `None`/`MISSING_VALUE` without turning numeric columns into `CATEGORICAL`.
  2. Benford suppression for headers containing `voucher`, `check`, `seq`, `line` and for near-arithmetic sequences (`>= 95%` of sorted-unique positive steps equal to the modal step, e.g., `5000..5199` missing `5100`).
  3. Formula injection precision: `=VLOOKUP("cmd", A:B, 2)` and quoted `"sh"` inside benign `.xlsx` formulas are NOT flagged, while `=REGISTER(...)`, `=IMAGE(...)`, `=_xlfn.IMAGE(...)`, and DDE command invocations (`=cmd|'/C calc'!A0`) ARE flagged `CRITICAL`.
  4. Physical row cap (`MAX_PHYSICAL_ROWS_STANDARD = 250_000`, `MAX_PHYSICAL_ROWS_DEMO = 62_500`) enforced on blank/styled filler rows in both CSV and XLSX readers.
- [x] T016 [US4] Implement the 4 hardening improvements in `backend/app/services/file_validator.py` and `backend/app/services/audit_engine.py` to turn T015 Green without regressing any existing Feature 002 tests.

---

## Phase 6: US5 — CI Guardrails & Whole-API Contract Parity (P2)

- [x] T017 [P] [US5] Add `test_real_create_task_request_protobuf_for_audit_and_batch` guarded by `tasks_v2 = pytest.importorskip("google.cloud.tasks_v2")` to `backend/tests/unit/test_cloud_tasks_and_gcs.py`, building real `tasks_v2.CreateTaskRequest` objects from `CloudTasksDispatcher` payloads for both audit jobs and batch evaluations.
- [ ] T018 [P] [US5] Create `backend/tests/unit/test_migration_safety.py` checking offline SQL from `alembic upgrade 0004_tx_batch_evaluations:head --sql` against destructive DDL (`DROP TABLE`, `DROP COLUMN`, `RENAME COLUMN`, `RENAME TO`, `ALTER COLUMN ... TYPE`, `ALTER COLUMN ... SET NOT NULL` without default) unless annotated with `# migration-safety: allow-contract`, plus unit tests validating the detector on synthetic safe, destructive, and annotated SQL snippets.
- [ ] T019 [US5] Create `backend/tests/contract/test_operational_hardening_openapi.py` enforcing byte-identical parity between `specs/005-operational-hardening-and-lifecycle/contracts/openapi.yaml` and `specs/openapi.yaml`, whole-API structural parity across all `19` operations and `17` `ErrorCode` values (including `POST /api/v1/internal/maintenance/sweep` and `GET /api/v1/audits/{job_id}/export` `200` JSON + binary), and adjust older subset checks in `test_executive_reporting_openapi.py` / `test_batch_anomaly_openapi.py` where `/export` `307` was superseded.
- [ ] T020 Run full verification gates: backend (`pytest -v`, `ruff check .`, `ruff format --check .`, `mypy app tests`) and frontend (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`), and update `CLAUDE.md` §6 and §8 to mark resolved debt items.
