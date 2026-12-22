# Implementation Plan: Feature 006 — Engine Precision, Numeral Guard & Cloud Tasks Hardening

**Branch**: `feat/006-engine-and-tasks-hardening` | **Date**: 2026-12-08 | **Spec**: `specs/006-engine-and-tasks-hardening/spec.md`

## Summary

A focused, zero-migration, zero-API-contract-change backend & CD hardening pass addressing the three remaining high-priority items from the Architect backlog:
1. **Benford header-token precision** (`statistical_engine.py`, `executive_report_service.py`)
2. **Numeral guard false-positive elimination** (`executive_report_service.py`, `batch_anomaly_service.py`)
3. **Cloud Tasks delivery & OIDC cert caching hardening** (`config.py`, `task_dispatcher.py`, `.env.example`, `.github/workflows/cd.yml`)

## Constitution Check

| Principle | Status | Notes |
| :--- | :--- | :--- |
| I. Strict English & Code Quality | PASS | 100% English; `ruff`, `mypy --strict`, `pytest --cov=app` (`>= 93%`) enforced. |
| II. Contract-First SDD | PASS | No OpenAPI or DB schema changes; existing contract parity tests remain green. |
| III. Red-Green-Refactor TDD | PASS | Every user story begins with failing unit tests before minimal production edits. |
| IV. Role Separation | PASS | `agy` authors `specs/006-*`; `claude` implements `backend/` and `.github/workflows/`. |
| V. Security by Design | PASS | Numeral guard keeps strict rejection of unverified financial figures; OIDC cache honors `max-age` and retries once on key rotation. |
| VI. GCP FinOps (< $10/mo) | PASS | Zero new GCP resources or third-party dependencies; reduces outbound cert fetches on Cloud Run. |

## Technical Design

### 1. Benford Monetary Column Eligibility (`US1`)
- Move `MONETARY_TOKENS` and `MONETARY_EXCLUSION_TOKENS` from `backend/app/services/executive_report_service.py` into `backend/app/services/statistical_engine.py`, and re-export/import them in `executive_report_service.py` so both services share a single definition.
- Add helper `_is_monetary_header(name: str) -> bool`:
  ```python
  tokens = _header_tokens(name)
  return bool(tokens & MONETARY_TOKENS) and not bool(tokens & MONETARY_EXCLUSION_TOKENS)
  ```
- In `_benford_ineligible(column, sample)`:
  - Keep `if sample.size < BENFORD_MIN_SAMPLE_SIZE: return True`.
  - Only suppress by header tokens when `not _is_monetary_header(column.name) and bool(_header_tokens(column.name) & (IDENTIFIER_TOKENS | TEMPORAL_TOKENS))`.
  - Keep `return _is_arithmetic_sequence(sample)`.
- Check `backend/tests/unit/test_demo_seed.py` (or wherever `sample_fingerprint()` is pinned): if `demo_ledger_anomalies.csv` or the Q3 sample has a column that becomes newly Benford-eligible, bump `SAMPLE_SEED_VERSION` and update the pinned fingerprint per `CLAUDE.md` §8.

### 2. Numeral Guard Precision (`US2`)
All prose parsing lives in `backend/app/services/executive_report_service.py` (`_prose_figures`, `_validate_prose_numerals`) and is reused by `backend/app/services/batch_anomaly_service.py` (`_validate_batch_prose_numerals`).

1. **Pre-scan masking / non-quantitative spans** (applied to a working copy of `text` inside `_prose_figures` before numeral extraction so masked spans never leak fragments):
   - **Fiscal year expressions**: `r"\b(?:fiscal(?:\s+year)?|FY)\s*\d{4}(?:\s*[-/]\s*(?:\d{4}|\d{2}))?\b"` (case-insensitive). Masks `fiscal 2025-2026`, `fiscal year 2026`, `FY2025-2026`, `FY 2025-26`, `FY2026` — never masks `$2025` or bare `2025`.
   - **Tier / structural labels**: `r"\b(?:tier|level|phase|section|annex|appendix)\s+\d+[A-Za-z]\b"` (case-insensitive). Masks `Tier 1B`, `Level 2M`, `Phase 1K` so `1B` is never parsed as 1 billion.
   - **Contextual remediation timeframes**: `r"(?<![$€£])\b(?:\d+(?:/\d+)*)\s*(?:m|min|mins|minute|minutes|h|hr|hrs|hour|hours|day|days|week|weeks|month|months)\b"` ONLY when every integer in the match belongs to `CONTEXTUAL_TIMEFRAME_FIGURES = frozenset({15, 30, 45, 60, 90, 120, 180, 365})` (plus existing `14, 24, 48, 72` — or simply when every integer is in `EXEMPT_TIMEFRAME_FIGURES | {15, 45, 120, 180, 365}`) AND the match is not immediately preceded by a currency code (`USD`, `EUR`, `GBP`, `BRL`, `CAD`, `AUD`, `JPY`, `CHF`) or currency symbol (`$`, `€`, `£`). This cleanly handles `15m`, `45/180 days`, `30/60/90 days`, `120 days`, `365 days` while still catching `$15m`, `$45`, `$180`, and `999 days`!
2. **Magnitude suffix & spelled-out magnitude parsing**:
   - Tighten `PROSE_MAGNITUDE_PATTERN` so lowercase single-letter `m` or `b` only scales when preceded by a currency symbol (`$`, `€`, `£`) or currency code (already split by `_GLUED_CURRENCY_BEFORE`), while uppercase `K`, `M`, `B`, `MM`, `MN`, `BN` and lowercase `k`, `mm`, `mn`, `bn` continue to scale normally.
   - Add `PROSE_WORD_MAGNITUDE_PATTERN = re.compile(rf"(?<![A-Za-z0-9_.,-])({_NUMBER})\s+(thousand|million|billion)\b", re.IGNORECASE)` with `WORD_MAGNITUDE_SCALES = {"THOUSAND": 1e3, "MILLION": 1e6, "BILLION": 1e9}`. Mask matched spans (or exclude via negative lookahead in `PROSE_NUMERAL_PATTERN`) so `45 thousand` is parsed once as `_ProseFigure("45 thousand", 45.0, 0, 1e3)` and NOT also as bare `45.0`.
3. **Benford theoretical percentages**:
   - In `_ground_truth_values` (`executive_report_service.py`): when `summary.benford_analyses` is non-empty, append `[math.log10(1.0 + 1.0 / d) * 100.0 for d in range(1, 10)]` so `_is_audit_figure` validates `30.1%`, `30.10%`, `30.103%` (and digits `2..9`) at any written precision up to 3 decimals.
4. **Batch ground truth (`batch_anomaly_service.py`)**:
   - In `batch_ground_truth_figures`:
     - Append `total - anomaly_count` (clean transaction count).
     - When `reconciled is not None`, append `reconciled.batch_risk_score`.

### 3. Cloud Tasks & OIDC Hardening (`US3`)
1. **Settings (`backend/app/core/config.py`, `.env.example`)**:
   - Add `CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS: int = Field(600, ge=15, le=1800)` (documented in `.env.example`).
2. **Thread-safe OIDC certificate cache (`backend/app/services/task_dispatcher.py`)**:
   - Implement `_CachedCertsRequest`:
     - Wraps an underlying `google.auth.transport.Request` (default `Request()`).
     - Uses `threading.Lock` + `dict[str, tuple[float, Any]]` keyed by `url`, using an injectable `clock: Callable[[], float] = time.monotonic` for deterministic unit tests.
     - Only caches `method.upper() == "GET"` responses with `status == 200`.
     - Parses `Cache-Control: max-age=<N>` (case-insensitive header lookup) and clamps TTL to `[60.0, 3600.0]` (fallback `300.0` if missing/unparseable).
     - Exposes `invalidate(url: str | None = None) -> None` and tracks whether the last call hit cache (or a helper `verify_with_cache(token, audience, certs_request)`).
   - In `_verify(token, audience)`:
     - Call `id_token.verify_oauth2_token(token, _CERTS_REQUEST, audience=audience)`.
     - If it raises `ValueError` and the cache had entries before/during verification, call `_CERTS_REQUEST.invalidate()` and retry `id_token.verify_oauth2_token` once.
     - `invalidate()` clears the cache at most once per `CERTS_REFETCH_COOLDOWN_SECONDS = 60.0` (checked and recorded under the lock) and returns whether it did; when it did not, `_verify` re-raises without a network call (amended 2026-12-22, AC-3.2).
3. **Cloud Tasks `dispatch_deadline` + deterministic task names + `AlreadyExists` (`backend/app/services/task_dispatcher.py`)**:
   - Pass `dispatch_deadline_seconds: int = 600` to `CloudTasksDispatcher.__init__` and `_cloud_tasks_dispatcher(...)` from `settings.CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS`.
   - Update `_create_task(job_id)` to pass `task_name=f"{self.queue_path}/tasks/audit-job-{job_id}"` and `_create_batch_task(batch_id)` to pass `task_name=f"{self.queue_path}/tasks/batch-eval-{batch_id}"`.
   - In `_enqueue(self, path: str, *, task_name: str)`:
     - Build task dict with:
       ```python
       "task": {
           "name": task_name,
           "dispatch_deadline": {"seconds": self.dispatch_deadline_seconds},
           "http_request": { ... },
       }
       ```
     - Catch `google.api_core.exceptions.AlreadyExists` (imported inside `_enqueue` or lazily alongside `google.api_core.exceptions`), log `logger.info("Cloud Tasks task %s already exists; treating as idempotent", task_name)`, and return normally.
4. **Cloud Run timeout alignment (`.github/workflows/cd.yml`)**:
   - Add `--timeout=600` to `gcloud run deploy quantis-api`.
   - Update `backend/tests/unit/test_cicd_workflows.py` to assert `--timeout=600` is present on `quantis-api` deploy.

## Verification Strategy
- Unit tests (DB-free): `test_statistical_engine.py`, `test_executive_report_service.py`, `test_batch_anomaly_service.py`, `test_cloud_tasks_and_gcs.py`, `test_config.py`, `test_cicd_workflows.py`, `test_demo_seed.py`.
- Full gates: `pytest -v` (coverage `>= 93%`), `ruff check .`, `ruff format --check .`, `mypy app tests`.
