# Feature Specification: Engine Precision, Numeral Guard & Cloud Tasks Hardening

**Feature Branch**: `feat/006-engine-and-tasks-hardening`  
**Created**: 2026-12-08  
**Status**: Verified & Signed Off (`agy` — 2026-12-08)  
**API / Schema Impact**: Zero changes to `specs/openapi.yaml` or Alembic migrations (all 19 operations and 17 `ErrorCode` values remain byte-identical); `specs/domain.md` §2.4 updated at sign-off for the Benford monetary-header exemption.

## Overview

Close the three remaining high-priority operational and engine-precision findings triaged after Feature 005 and PR #31:
1. **Benford Monetary Column Eligibility (US1)**: Stop suppressing genuine monetary columns (`invoice_amount`, `amount_due`, `account_balance`, `check_amount`, `voucher_total`, `transaction_amount`, `posted_amount`) from Benford's Law analysis when their header mixes an entity/state token with a monetary token.
2. **Numeral Guard Precision (US2)**: Eliminate safe false-positive fallbacks in the LLM prose numeral guard (both Executive Reports and Transaction Batch Evaluations) for fiscal year ranges, tier/section labels, non-currency minute suffixes, spelled-out magnitudes, exact Benford percentages, standard remediation horizons, clean transaction counts, and the reconciled batch risk score — while preserving 100% rejection of hallucinated financial figures.
3. **Cloud Tasks & OIDC Delivery Hardening (US3)**: Cache Google's OIDC public certificates in memory with key-rotation retry, configure an explicit Cloud Tasks `dispatch_deadline` aligned with the Cloud Run request timeout (`600s`), and assign deterministic task names with idempotent `AlreadyExists` handling.

---

## User Stories & Acceptance Criteria

### US1 — Accurate Benford Eligibility on Monetary Columns (Priority: P1)
As a financial auditor uploading a ledger with standard accounting column names (`invoice_amount`, `amount_due`, `account_balance`, `check_amount`, `voucher_total`, `transaction_amount`, `posted_amount`), I want Benford's Law analysis to run on those numeric columns instead of silently marking them ineligible, while still skipping true identifier, date, and sequential columns (`invoice_id`, `invoice_number`, `account_no`, `due_date`, `check_number`, `voucher_no`, `invoice_amount_id`).

- **AC-1.1**: A numeric column with `>= 30` positive values (`BENFORD_MIN_SAMPLE_SIZE = 30`, per `specs/domain.md` §2.4, and not an arithmetic sequence) whose header contains at least one token from `MONETARY_TOKENS` and zero tokens from `MONETARY_EXCLUSION_TOKENS` MUST be Benford-eligible even if it also contains an entity/state token from `IDENTIFIER_TOKENS` or `TEMPORAL_TOKENS` (e.g., `invoice_amount`, `amount_due`, `account_balance`, `check_amount`, `voucher_total`, `transaction_amount`, `posted_amount`).
- **AC-1.2**: Columns containing hard identifier or temporal exclusion tokens (`MONETARY_EXCLUSION_TOKENS`, e.g., `invoice_id`, `invoice_number`, `account_no`, `due_date`, `amount_date`, `invoice_amount_id`, `payment_year`, `check_num`) MUST remain Benford-ineligible.
- **AC-1.3**: Columns with no monetary token that match `IDENTIFIER_TOKENS | TEMPORAL_TOKENS` (e.g., `invoice`, `voucher`, `check`, `seq`, `line`, `posted`, `due`) MUST remain Benford-ineligible.
- **AC-1.4**: Sample size (`< 30` positive values) and arithmetic-sequence suppression (`_is_arithmetic_sequence`) MUST continue to apply to all columns, including monetary ones.
- **AC-1.5**: If any preloaded demo sample's persisted output changes as a result of newly eligible monetary columns, `SAMPLE_SEED_VERSION` and the pinned `sample_fingerprint()` test MUST be bumped and re-pinned cleanly.

### US2 — Reduced False-Positive Fallbacks in LLM Numeral Guards (Priority: P1)
As a user viewing an AI-generated Executive Report or Transaction Batch narrative (`gemini-4-hydrogen`), I want valid audit prose using standard business phrasing (`fiscal 2025-2026`, `Tier 1B`, `15m`, `45 thousand`, `30.103%`, `45/180 days`, clean count `55 of 60`, or the response's own reconciled `batch_risk_score`) to be accepted without unnecessary fallback to deterministic templates, while any unverified or fabricated financial figure is still strictly rejected.

- **AC-2.1 (Fiscal years)**: Year references explicitly prefixed by `fiscal` or `FY` (case-insensitive, e.g., `fiscal 2025-2026`, `fiscal 2026`, `FY2025-2026`, `FY 2025-26`, `FY2026`) MUST NOT trip the numeral guard. Unprefixed standalone 4-digit numbers (e.g., `$2025`, `2025 anomalies`) MUST still be validated against the allow-list.
- **AC-2.2 (Tier/level labels & lowercase minutes)**:
  - Alphanumeric labels preceded by `Tier`, `Level`, `Phase`, `Section`, `Annex`, or `Appendix` (e.g., `Tier 1B`, `Level 2M`, `Phase 1K`) MUST NOT be parsed as magnitude-suffixed currency/quantities (`1 billion`, `2 million`).
  - Lowercase `m` without a leading currency symbol or ISO currency code (e.g., `15m`, `30m`, `120m` for minutes) MUST NOT be parsed as millions (`15e6`); non-horizon values like `25m` are validated as their written number (`25`) rather than skipped. Currency-prefixed or uppercase forms (`$15m`, `USD 15m`, `15M`, `$1.2M`, `143K`, `2.5B`, `1.2MM`) MUST continue to be parsed and validated as scaled magnitudes.
- **AC-2.3 (Spelled-out magnitudes)**: Figures followed by `thousand`, `million`, or `billion` (case-insensitive, e.g., `45 thousand`, `$1.2 million`, `2.5 billion`) MUST be scaled (`1e3`, `1e6`, `1e9`) and validated at their written precision against the allow-list (e.g., `45 thousand` passes when `45,000` is in `allowed`, and fails when only `40,000` is in `allowed`).
- **AC-2.4 (Benford exact percentages)**: When Benford analysis is present in an audit report, exact theoretical first-digit percentages (`log10(1 + 1/d) * 100` for `d = 1..9`, e.g., `30.1%`, `30.10%`, `30.103%`) MUST pass validation at any precision up to 3 decimals.
- **AC-2.5 (Standard remediation timeframes)**: Common horizon figures (`15`, `45`, `120`, `180`, `365`) when explicitly paired with a time unit (`minutes`, `mins`, `hours`, `hrs`, `days`, `weeks`, `months`) — including slash- or hyphen-separated pairs like `45/180 days`, `30/60/90 days`, or `15-45 days` — MUST pass validation. Standalone `$45` or `$180` without a time unit MUST still be rejected if not in `allowed`.
- **AC-2.6 (Batch clean count & reconciled batch score)**:
  - `batch_ground_truth_figures` MUST include `total - anomaly_count` (clean transaction count, e.g., `55` in `"55 of 60 transactions are clean"`).
  - When `reconciled` is provided to `batch_ground_truth_figures`, it MUST include `reconciled.batch_risk_score` (the clamped, baseline-floored score actually returned by the API; this intentionally supersedes prior Architect ruling T026c for `batch_risk_score` only so valid prose quoting the returned score does not false-positive fallback), while continuing to exclude arbitrary unverified model numbers (e.g., raw unflagged row indices/amounts or ungrounded `confidence_score` values).
- **AC-2.7 (No regression on hallucination blocking)**: Every existing hallucination rejection test in `test_executive_report_service.py` and `test_batch_anomaly_service.py` MUST continue to fail/fall back as before.

### US3 — Cloud Tasks & OIDC Delivery Hardening (Priority: P1)
As a platform operator running `quantis-api` on Cloud Run (`min-instances=0`, `max-instances=2`), I want Cloud Tasks deliveries to verify OIDC tokens without refetching Google's certificates on every request, enforce an explicit `dispatch_deadline` aligned with Cloud Run's timeout for 100k-row audits, and deduplicate enqueued tasks by deterministic name.

- **AC-3.1 (OIDC certificate caching)**: `verify_cloud_tasks_oidc_token` MUST use a thread-safe in-memory TTL cache for Google's OIDC certificate HTTP responses (zero new third-party dependencies), honoring `Cache-Control: max-age=<N>` clamped to `[60, 3600]` seconds (default `300s` if header absent).
- **AC-3.2 (Key-rotation safety with bounded refetches)**: If `id_token.verify_oauth2_token` fails with `ValueError` while using a cached certificate response, the verifier MUST invalidate the cache once and retry verification with a fresh network fetch before rejecting with `401 AUTH_TOKEN_INVALID`, unless a forced refetch already ran within the last `CERTS_REFETCH_COOLDOWN_SECONDS` (`60`): then it MUST reject with the same `401` without a network call. Checking the cooldown and invalidating the cache MUST be one atomic step under the cache lock. *(Amended 2026-12-22, PR #41 review: without the cooldown, every forged token cost one blocking request to `googleapis.com`. Google's old and new keys overlap for hours, and Cloud Tasks redelivers after a `401`, so rotation safety is preserved.)*
- **AC-3.3 (Explicit `dispatch_deadline` & Cloud Run timeout)**:
  - Add `CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS: int = Field(600, ge=15, le=1800)` to `Settings` and `.env.example`.
  - `CloudTasksDispatcher._enqueue` MUST include `"dispatch_deadline": {"seconds": self.dispatch_deadline_seconds}` on every created task (verified against real `tasks_v2.CreateTaskRequest` protobuf).
  - `.github/workflows/cd.yml` MUST pass `--timeout=600` to `gcloud run deploy quantis-api`, pinned by `backend/tests/unit/test_cicd_workflows.py`.
- **AC-3.4 (Deterministic task naming & idempotent `AlreadyExists`)**:
  - Audit job tasks MUST be named `f"{self.queue_path}/tasks/audit-job-{job_id}"`.
  - Batch evaluation tasks MUST be named `f"{self.queue_path}/tasks/batch-eval-{batch_id}"`.
  - If `create_task` raises `google.api_core.exceptions.AlreadyExists`, `_enqueue` MUST log an `INFO` message and return cleanly (idempotent success) without failing the `202 Accepted` response.

---

## Functional Requirements
- **FR-001**: Consolidate `MONETARY_TOKENS` and `MONETARY_EXCLUSION_TOKENS` in `backend/app/services/statistical_engine.py` (single source of truth, re-imported by `executive_report_service.py`) and exempt monetary columns (matching `MONETARY_TOKENS` and not `MONETARY_EXCLUSION_TOKENS`) from header-token Benford suppression.
- **FR-002**: Preserve `IDENTIFIER_TOKENS` and `TEMPORAL_TOKENS` behavior for partial-duplicate key inference (`_is_identifier_column`) without regressing Feature 002/005 key detection.
- **FR-003**: Update `_prose_figures` and numeral validation in `backend/app/services/executive_report_service.py` (shared with `batch_anomaly_service.py`) to handle fiscal year prefixes, `Tier/Level/Phase/Section/Annex/Appendix` labels, lowercase non-currency `m` durations, spelled-out magnitudes (`thousand`/`million`/`billion`), and contextual timeframe horizons (`45/180 days`, etc.).
- **FR-004**: Add exact Benford theoretical first-digit percentages (`log10(1 + 1/d) * 100` for `d = 1..9`) to `_ground_truth_values` when `summary.benford_analyses` is non-empty.
- **FR-005**: Add `total - anomaly_count` and `reconciled.batch_risk_score` (when `reconciled` is provided) to `batch_ground_truth_figures` in `backend/app/services/batch_anomaly_service.py`.
- **FR-006**: Implement thread-safe `_CachedCertsRequest` in `backend/app/services/task_dispatcher.py` with `Cache-Control: max-age` clamping (`[60, 3600]`, default `300s`) and single retry on cache-backed `ValueError`, forced at most once per `CERTS_REFETCH_COOLDOWN_SECONDS` (`60`).
- **FR-007**: Add `CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS` (`15..1800`, default `600`) to `Settings` / `.env.example`, pass `dispatch_deadline` and deterministic `name` in `CloudTasksDispatcher._enqueue`, handle `AlreadyExists` idempotently, and align `cd.yml` Cloud Run `--timeout=600`.

## Success Criteria
- **SC-001**: `invoice_amount`, `amount_due`, `account_balance`, `check_amount`, and `voucher_total` run Benford's Law when `>= 30` positive non-sequential values exist, while `invoice_id`, `account_no`, `due_date`, and `invoice_amount_id` remain ineligible.
- **SC-002**: All documented false-positive phrases (`fiscal 2025-2026`, `Tier 1B`, `15m`, `45 thousand`, `30.103%`, `45/180 days`, `"55 of 60"`, reconciled batch score) pass the numeral guard, while fabricated figures (`$15m`, `46 thousand`, `$45`, `$2025`) are still rejected.
- **SC-003**: Repeated OIDC verifications within `max-age` invoke the underlying HTTP transport once; a key-rotation `ValueError` triggers exactly one cache invalidation + fresh fetch, and any number of refused tokens triggers at most one forced fetch per 60 seconds.
- **SC-004**: Real `tasks_v2.CreateTaskRequest` protobuf tests verify `name` and `dispatch_deadline` for both audit and batch tasks, and `cd.yml` pins `--timeout=600`.
- **SC-005**: All verification gates pass: `pytest -v` (coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`, and OpenAPI contract parity remains untouched.
