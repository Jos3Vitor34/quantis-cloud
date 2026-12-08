# Tasks: Feature 006 — Engine Precision, Numeral Guard & Cloud Tasks Hardening

**Input**: Design documents from `specs/006-engine-and-tasks-hardening/` (`spec.md`, `plan.md`).  
**Prerequisites**: Features `001`–`005`, Polish Group 1, pt-BR UI, and PR #31 (`google-cloud-aiplatform` removal) merged on `main`.  
**Tests**: Strict Red-Green-Refactor TDD is **NON-NEGOTIABLE** (Constitution Principle III). Write failing tests first (Red commit), confirm expected failure, then implement minimal code (Green commit). Zero changes to `specs/openapi.yaml` or database schema.

---

## Phase 1: US1 — Benford Monetary Column Eligibility (P1)

- [x] T001 [US1] Write failing unit tests in `backend/tests/unit/test_statistical_engine.py` verifying that numeric columns (`>= 30` positive non-sequential values) named `invoice_amount`, `amount_due`, `account_balance`, `check_amount`, `voucher_total`, `transaction_amount`, and `posted_amount` ARE Benford-eligible, while `invoice_id`, `invoice_number`, `account_no`, `due_date`, `invoice_amount_id`, `check_num`, `voucher`, and arithmetic sequences REMAIN ineligible.
- [x] T002 [US1] Consolidate `MONETARY_TOKENS` and `MONETARY_EXCLUSION_TOKENS` into `backend/app/services/statistical_engine.py` (re-imported by `backend/app/services/executive_report_service.py`), add `_is_monetary_header`, and update `_benford_ineligible` so monetary columns are not suppressed by `IDENTIFIER_TOKENS | TEMPORAL_TOKENS`; verify T001 turns Green and check whether `sample_fingerprint()` requires a `SAMPLE_SEED_VERSION` bump.

---

## Phase 2: US2 — Numeral Guard False-Positive Elimination (P1)

- [x] T003 [US2] Write failing unit tests in `backend/tests/unit/test_executive_report_service.py` covering:
  - Passing phrases: `fiscal 2025-2026`, `FY2025-2026`, `FY 2025-26`, `Tier 1B`, `Level 2M`, `15m`, `45/180 days`, `30/60/90 days`, `45 thousand` (when `45,000` is in `allowed`), `$1.2 million` (when `1,200,000` is in `allowed`), and `30.103%` (when Benford analysis is present).
  - Still-rejected hallucinations: `$2025`, `2025 anomalies`, `$15m` (when `15,000,000` is not allowed), `15M` (unverified), `46 thousand` (when only `45,000` is allowed), `$45` / `$180` (without a time unit), and `999 days`.
- [x] T004 [US2] Implement fiscal-year, structural-label (`Tier`/`Level`/`Phase`/`Section`/`Annex`/`Appendix`), contextual timeframe (`15m`, `45/180 days`, etc.), currency-aware lowercase magnitude, spelled-out magnitude (`thousand`/`million`/`billion`), and exact Benford theoretical percentage support in `backend/app/services/executive_report_service.py` to turn T003 Green.
- [x] T005 [US2] Write failing unit tests in `backend/tests/unit/test_batch_anomaly_service.py` verifying that `batch_ground_truth_figures` and `_validate_batch_prose_numerals` accept clean transaction counts (`total - anomaly_count`, e.g., `"55 of 60 transactions are clean"`), the reconciled `batch_risk_score` when the model raises it above the deterministic baseline, and the shared prose phrases from T003 (`fiscal 2025-2026`, `Tier 1B`, `45 thousand`, `45/180 days`), while still rejecting unverified amounts, unflagged row indices, and fabricated scores.
- [x] T006 [US2] Update `batch_ground_truth_figures` in `backend/app/services/batch_anomaly_service.py` to include `total - anomaly_count` and `reconciled.batch_risk_score` (when `reconciled is not None`) to turn T005 Green.

---

## Phase 3: US3 — Cloud Tasks & OIDC Delivery Hardening (P1)

- [x] T007 [US3] Write failing unit tests in `backend/tests/unit/test_config.py` for `CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS` (default `600`, valid range `15..1800`, rejects `< 15` and `> 1800`).
- [x] T008 [US3] Add `CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS: int = Field(600, ge=15, le=1800)` to `backend/app/core/config.py` and document it in `.env.example` to turn T007 Green.
- [x] T009 [US3] Write failing unit tests in `backend/tests/unit/test_cloud_tasks_and_gcs.py` for `_CachedCertsRequest` and `_verify`:
  - Repeated `GET` calls within `Cache-Control: max-age` invoke the underlying transport once.
  - Expired cache entries trigger a fresh fetch; `max-age` is clamped to `[60, 3600]` seconds (default `300s` when absent); non-200 responses are not cached.
  - A `ValueError` from `id_token.verify_oauth2_token` on a cached response invalidates the cache once and retries with a fresh fetch (succeeding when rotated keys match, still returning `401` when genuinely invalid).
- [x] T010 [US3] Implement thread-safe `_CachedCertsRequest` and single cache-invalidation retry in `backend/app/services/task_dispatcher.py` to turn T009 Green.
- [x] T011 [US3] Write failing unit tests in `backend/tests/unit/test_cloud_tasks_and_gcs.py` verifying:
  - `CloudTasksDispatcher` sets `"name": f"{queue_path}/tasks/audit-job-{job_id}"` (audit) and `f"{queue_path}/tasks/batch-eval-{batch_id}"` (batch) plus `"dispatch_deadline": {"seconds": dispatch_deadline_seconds}`.
  - Real `tasks_v2.CreateTaskRequest` protobuf test (`test_real_create_task_request_protobuf_for_audit_and_batch`) parses both `name` and `dispatch_deadline` cleanly.
  - `google.api_core.exceptions.AlreadyExists` from `create_task` is logged at `INFO` and treated as idempotent success (no exception raised).
- [x] T012 [US3] Update `CloudTasksDispatcher` and `get_task_dispatcher` in `backend/app/services/task_dispatcher.py` to pass `dispatch_deadline_seconds`, set deterministic task names, and handle `AlreadyExists` idempotently to turn T011 Green.
- [x] T013 [US3] Add a failing test in `backend/tests/unit/test_cicd_workflows.py` asserting that `.github/workflows/cd.yml` passes `--timeout=600` to `gcloud run deploy quantis-api`, then add `--timeout=600` to `.github/workflows/cd.yml` to turn it Green.

---

## Phase 4: Verification & Handoff

- [x] T014 Run all backend verification gates from `backend/`: `pytest -v` (coverage `>= 93%`, including all contract parity tests untouched), `ruff check .`, `ruff format --check .`, and `mypy app tests`.
- [x] T015 Update `CLAUDE.md` §6 and §8 to record Feature 006 completion and prune the three resolved high-priority items, then report to the user for `agy` sign-off.
