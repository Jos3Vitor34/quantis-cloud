---
description: "Dependency-ordered TDD task list for Feature 004: Automated Quality & Cloud Delivery Pipeline, Scalable Runtime & Intelligent Financial Anomaly Detection"
---

# Tasks: Automated Quality & Cloud Delivery Pipeline, Scalable Runtime & Intelligent Financial Anomaly Detection

**Input**: Design documents from `/specs/004-automated-cloud-delivery-anomaly-detection/`  
**Prerequisites**: [plan.md](./plan.md) (required), [spec.md](./spec.md) (required), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/openapi.yaml](./contracts/openapi.yaml), [quickstart.md](./quickstart.md)  
**Tests**: Strict Red-Green-Refactor TDD is MANDATORY per Constitution Principle III and feature specification (`SC-001`–`SC-005`). Within every user story phase, test tasks MUST be authored and verified to fail before implementing application logic.  
**Organization**: Tasks are grouped by phase and user story (`US1`, `US2`, `US3`) to enable independent implementation, testing, and incremental delivery.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (operates on distinct files with no unmet dependencies)
- **[Story]**: Maps the task to a specific user story (`[US1]`, `[US2]`, `[US3]`)
- Every task includes an explicit repository-relative file path and verbatim constraints from `data-model.md` and `contracts/openapi.yaml`

---

## Phase 1: Setup (Shared Infrastructure & Dependencies)

**Purpose**: Install Google Cloud AI Platform / pytest coverage dependencies (`google-cloud-aiplatform`, `pytest-cov`), configure mypy typing overrides, and update `.env.example` with Feature 004 configuration defaults.

- [x] T001 Add Feature 004 Python dependencies (`google-cloud-aiplatform>=1.70.0,<2` under `[project].dependencies`, `pytest-cov>=6.0,<7` under `[project.optional-dependencies].dev`, and `[[tool.mypy.overrides]]` for `["google.cloud.aiplatform", "google.cloud.aiplatform.*", "vertexai", "vertexai.*"]` with `ignore_missing_imports = true`) in `backend/pyproject.toml` and `backend/uv.lock`
- [x] T002 [P] Add Feature 004 environment variable default (`BATCH_EVALUATION_RATE_LIMIT_PER_HOUR=10`, preserving `127.0.0.1` loopback for `DATABASE_URL`) in `.env.example`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core settings, error codes, `TransactionBatchEvaluation` & `FlaggedTransactionAnomaly` SQLAlchemy 2.0 models, Alembic migration `0004`, Pydantic v2 schemas with clamped validators, Feature 003 contract test slice isolation, and frontend TypeScript interfaces that MUST be complete before any user story begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [x] T003 Extend `Settings` with `BATCH_EVALUATION_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)` in `backend/app/core/config.py` (with unit tests in `backend/tests/unit/test_config.py`)
- [x] T004 [P] Extend `ErrorCode` enum with `BATCH_EVALUATION_NOT_FOUND = "BATCH_EVALUATION_NOT_FOUND"` and `BATCH_EVALUATION_RATE_LIMITED = "BATCH_EVALUATION_RATE_LIMITED"` (placed before `VALIDATION_ERROR`, matching the exact enum order in `specs/openapi.yaml` `ErrorResponse.error_code`) in `backend/app/core/exceptions.py`, and scope `backend/tests/contract/test_executive_reporting_openapi.py` to validate the Feature 001 + 002 + 003 slice against `specs/003-executive-reporting-engine/contracts/openapi.yaml` (using subset checks `<=` against `CANONICAL_SPEC` (`specs/openapi.yaml`) for operations, component schemas, and ordered `ErrorResponse.error_code` enum values, following the exact pattern in `backend/tests/contract/test_audits_openapi.py`) so all existing Feature 001, 002, and 003 contract tests stay 100% green independently across Phases 2–6
- [x] T005 Create `TransactionBatchEvaluation` (`transaction_batch_evaluations` table) and `FlaggedTransactionAnomaly` (`flagged_transaction_anomalies` table) SQLAlchemy 2.0 declarative models with verbatim constraints from `data-model.md` (`TransactionBatchEvaluation`: `id` UUID PK default `uuid.uuid4`, `user_id` UUID nullable FK -> `users.id` `ON DELETE CASCADE` indexed, `is_sample` Boolean default `False` indexed, `batch_name` `String(255)`, `status` `String(32)` default `'COMPLETED'` indexed with `CHECK (status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED'))`, `evaluation_mode` `String(32)` default `'DETERMINISTIC_FALLBACK'` with `CHECK (evaluation_mode IN ('INTELLIGENT', 'DETERMINISTIC_FALLBACK'))`, `is_fallback` Boolean default `True`, `model_name` `String(128)` default `'deterministic-fallback-v1'`, `currency` `String(8)` default `'USD'`, `total_transactions` Integer with `CHECK (total_transactions >= 1 AND total_transactions <= 1000)`, `total_monetary_volume` Float default `0.0` with `CHECK (total_monetary_volume >= 0.0)`, `total_anomalous_exposure` Float default `0.0` with `CHECK (total_anomalous_exposure >= 0.0)`, `batch_risk_score` Float default `0.0` with `CHECK (batch_risk_score >= 0.0 AND batch_risk_score <= 100.0)`, `risk_tier` `String(32)` default `'LOW'` with `CHECK (risk_tier IN ('LOW', 'MODERATE', 'ELEVATED', 'CRITICAL'))`, `anomaly_count` Integer default `0` with `CHECK (anomaly_count >= 0)`, `summary_narrative` Text default `''`, `storage_key` `String(512)` nullable, `error_message` Text nullable, `completed_at` `DateTime(timezone=True)` nullable, `CHECK ((is_sample AND user_id IS NULL) OR (NOT is_sample AND user_id IS NOT NULL))` named `sample_ownership`, and composite index `ix_batch_evaluations_user_created_at (user_id, created_at DESC)`; `FlaggedTransactionAnomaly`: `id` UUID PK default `uuid.uuid4`, `batch_evaluation_id` UUID FK -> `transaction_batch_evaluations.id` `ON DELETE CASCADE` indexed, `transaction_id` `String(128)`, `row_index` Integer with `CHECK (row_index >= 1)`, `anomaly_category` `String(64)` with `CHECK (anomaly_category IN ('AMOUNT_OUTLIER', 'DUPLICATE_TRANSACTION', 'ROUND_NUMBER_SPIKE', 'THRESHOLD_SPLITTING', 'SUSPICIOUS_DESCRIPTION_OR_INJECTION'))`, `severity` `String(16)` with `CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL'))`, `confidence_score` Float with `CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0)`, `amount` Float, `counterparty` `String(255)`, `transaction_timestamp` `String(64)`, `audit_flags` `JSONB` default `list`, `explanation` Text, and composite index `ix_flagged_tx_batch_severity (batch_evaluation_id, severity, row_index)`) in `backend/app/models/transaction_batch.py` and export both in `backend/app/models/__init__.py`
- [x] T006 Create Alembic migration `0004_create_transaction_batch_evaluations` (`revision = "0004_tx_batch_evaluations"`, `down_revision = "0003_exec_report_export"`) creating and dropping `transaction_batch_evaluations` and `flagged_transaction_anomalies` with all check constraints and indexes in `backend/alembic/versions/0004_create_transaction_batch_evaluations.py` (and extend `backend/tests/unit/test_audit_models.py` and `backend/tests/integration/test_migrations.py`)
- [x] T007 [P] Create Pydantic v2 schemas in `backend/app/schemas/batch.py` with verbatim constraints from `data-model.md` and `specs/openapi.yaml`: `HealthResponse` (`status: Literal["ok"] = "ok"`, `service: str = "quantis-api"`, `environment: Literal["local", "staging", "production"]`, `version: str = "0.1.0"`, with `json_schema_serialization_defaults_required=True`); `TransactionItemInput` (`transaction_id: str` `min_length=1, max_length=128`, `timestamp: str` `min_length=4, max_length=64`, `amount: float` finite check, `counterparty: str` `min_length=1, max_length=255`, `category: str | None = Field(default=None, max_length=128)`, `description: str | None = Field(default=None, max_length=500)`); `TransactionBatchCreateRequest` (`batch_name: str` `min_length=1, max_length=255`, `currency: str = Field(default="USD", min_length=3, max_length=8, pattern=r"^[A-Z]{3,8}$")`, `sync: bool = True`, `transactions: list[TransactionItemInput] = Field(min_length=1, max_length=1000)`); `FlaggedTransactionAnomalyResponse` (`confidence_score: float = Field(ge=0.0, le=1.0)`, `anomaly_category: Literal["AMOUNT_OUTLIER", "DUPLICATE_TRANSACTION", "ROUND_NUMBER_SPIKE", "THRESHOLD_SPLITTING", "SUSPICIOUS_DESCRIPTION_OR_INJECTION"]`, `severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]`, etc.); `TransactionBatchEvaluationSummaryResponse` (`batch_risk_score: float = Field(ge=0.0, le=100.0)`, `status: Literal["QUEUED", "RUNNING", "COMPLETED", "FAILED"]`, `evaluation_mode: Literal["INTELLIGENT", "DETERMINISTIC_FALLBACK"]`, `risk_tier: Literal["LOW", "MODERATE", "ELEVATED", "CRITICAL"]`, etc.); `TransactionBatchEvaluationResponse` (extending summary with `anomalies: list[FlaggedTransactionAnomalyResponse]`); `TransactionBatchEvaluationListResponse` (`items: list[TransactionBatchEvaluationSummaryResponse]`, `total: int`); and clamping helpers `clamp_batch_risk_score(v: float) -> float` (`round(max(0.0, min(100.0, float(v))), 2)`) and `clamp_confidence_score(v: float) -> float` (`round(max(0.0, min(1.0, float(v))), 4)`)
- [x] T008 [P] Create `frontend/src/types/batch.ts` with mirrored TypeScript interfaces (`BatchEvaluationStatus`, `BatchEvaluationMode`, `BatchRiskTier`, `TransactionAnomalyCategory`, `TransactionItemInput`, `TransactionBatchCreateRequest`, `FlaggedTransactionAnomalyResponse`, `TransactionBatchEvaluationSummaryResponse`, `TransactionBatchEvaluationResponse`, `TransactionBatchEvaluationListResponse`, `HealthResponse`) and add `BATCH_EVALUATION_NOT_FOUND` and `BATCH_EVALUATION_RATE_LIMITED` to `ErrorCode` in `frontend/src/types/auth.ts` (and user-facing messages in `frontend/src/services/describeError.ts`)

**Checkpoint**: Foundation ready — `TransactionBatchEvaluation` & `FlaggedTransactionAnomaly` models, Alembic migration `0004`, Pydantic v2 schemas + clamping helpers, Feature 003 contract test slice isolation, and TypeScript contracts are in place. User Story phases can now proceed.

---

## Phase 3: User Story 1 - Automated Quality Verification & Continuous Cloud Delivery (Priority: P1) 🎯 MVP

**Goal**: Deliver the unauthenticated service readiness and smoke check probe (`GET /api/v1/health` returning `HealthResponse`), the automated pre-merge quality gate workflow (`.github/workflows/ci.yml` running `gitleaks`, `ruff check`, `ruff format --check`, `mypy app tests`, `pytest --cov=app`, `eslint`, `tsc --noEmit`, and `vitest run`), and the keyless continuous cloud delivery workflow (`.github/workflows/cd.yml` authenticating via GCP Workload Identity Federation `google-github-actions/auth@v2` with zero static keys, pushing multi-stage Docker images to Artifact Registry, deploying candidate revisions to Cloud Run with `--no-traffic`, running startup/readiness + `/api/v1/health` smoke checks, and shifting 100% traffic with zero downtime).

**Independent Test**: Request `GET /api/v1/health` and verify `200 OK` conforms to `HealthResponse` (`status="ok"`, `service="quantis-api"`, `environment`, `version="0.1.0"`) without opening a database connection; run `pytest backend/tests/unit/test_cicd_workflows.py` and `pytest backend/tests/contract/test_batch_anomaly_openapi.py -k health` to verify that `.github/workflows/ci.yml` and `.github/workflows/cd.yml` enforce all quality gates, WIF keyless authentication, `--no-traffic` candidate deployment, `/api/v1/health` smoke verification, and traffic preservation on failure (`FR-001`–`FR-004`).

### Tests for User Story 1 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T009 [P] [US1] Write contract tests validating `GET /api/v1/health` (`operationId: getServiceHealth`, `tags: ["system"]`, no `security` requirement, `200 OK` conforming to `HealthResponse` schema) against `specs/openapi.yaml` in `backend/tests/contract/test_batch_anomaly_openapi.py`
- [x] T010 [P] [US1] Write unit tests in `backend/tests/unit/test_cicd_workflows.py` parsing `.github/workflows/ci.yml` and `.github/workflows/cd.yml` with `pyyaml` and verifying: (1) `ci.yml` triggers on `pull_request` (`main`) and `push`, defines `concurrency` with `cancel-in-progress: true`, runs `gitleaks/gitleaks-action@v2`, provisions `postgres:16-alpine` on `127.0.0.1:5432`, runs `ruff check .`, `ruff format --check .`, `mypy app tests`, `alembic upgrade head`, and `pytest --cov=app`, and runs frontend `npm ci`, `npm run lint`, `npx tsc --noEmit`, `npx vitest run`, and `npm run build`; (2) `cd.yml` triggers on `push` to `main` and `workflow_dispatch`, serializes runs via `concurrency` (`cancel-in-progress: false`), sets `permissions: { contents: read, id-token: write }`, authenticates via `google-github-actions/auth@v2` using `workload_identity_provider` and `service_account` with zero `credentials_json` or static keys (`FR-003`), builds and pushes `quantis-api` and `quantis-web` images to Artifact Registry, deploys to Cloud Run (`us-central1`, `--min-instances=0`, `--max-instances=2`, `--no-traffic`, `--tag`), executes a smoke check against `/api/v1/health` before running `gcloud run services update-traffic --to-latest`, and preserves 100% traffic on the previous revision if the smoke check fails (`FR-004`)

### Implementation for User Story 1 (Green & Refactor Phase)

- [x] T011 [US1] Implement `GET /api/v1/health` endpoint (`operation_id="getServiceHealth"`, `tags=["system"]`, `response_model=HealthResponse`, returning `HealthResponse(status="ok", service="quantis-api", environment=settings.ENV, version="0.1.0")` without touching the database) in `backend/app/api/v1/endpoints/health.py` and mount `health.router` in `backend/app/api/v1/router.py`
- [x] T012 [P] [US1] Create `.github/workflows/ci.yml` implementing the automated pre-merge quality, security (`gitleaks`), static type-checking (`ruff`, `mypy`, `eslint`, `tsc --noEmit`), and test coverage (`pytest --cov=app`, `vitest run`, `npm run build`) pipeline per `research.md` Section 1.1
- [x] T013 [P] [US1] Create `.github/workflows/cd.yml` implementing keyless GCP Workload Identity Federation (`google-github-actions/auth@v2`), Artifact Registry Docker build/push, Alembic migration runner, Cloud Run `--no-traffic` candidate deployment (`min-instances=0`, `max-instances=2`), post-deployment `/api/v1/health` smoke check, and zero-downtime `gcloud run services update-traffic --to-latest` rollout per `research.md` Section 1.2

**Checkpoint**: User Story 1 (P1 MVP) is complete and independently testable — `GET /api/v1/health` is live and contract-verified, and `.github/workflows/ci.yml` + `.github/workflows/cd.yml` pass all structural and governance validations.

---

## Phase 4: User Story 2 - Scalable Cloud Runtime, Artifact Storage & Asynchronous Workload Queuing (Priority: P2)

**Goal**: Extend the cloud storage and asynchronous workload queuing adapters (`StorageProvider` and `TaskDispatcher`) to support temporary JSON transaction batch payloads (`{batch_id}.batch.json`), asynchronous Cloud Tasks dispatch (`dispatch_batch_evaluation`), and OIDC-authenticated worker execution (`POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`) with idempotent claim semantics, bounded retries, and mocked GCP test fixtures.

**Independent Test**: Verify `batch_key(batch_id)` (`{uuid}.batch.json`) is accepted by `StorageProvider` (`LocalStorageProvider` and mocked `GCSStorageProvider` with `"application/json"` content type); verify `TaskDispatcher.dispatch_batch_evaluation` dispatches to `BackgroundTasks` in `ENV=local` and enqueues an OIDC-signed HTTP `POST` task targeting `{CLOUD_TASKS_HANDLER_URL}/api/v1/internal/tasks/batch-evaluations/{batch_id}` in `ENV=production`; verify `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` rejects unauthenticated/forged requests with `401 AUTH_TOKEN_INVALID` and processes queued batch evaluations idempotently (`200 OK` `MessageResponse`) when presented with a valid OIDC token.

### Tests for User Story 2 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T014 [P] [US2] Write contract tests validating `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` (`operationId: executeBatchEvaluationTask`, `tags: ["tasks"]`, `security: [{"BearerAuth": []}]`, `200 OK` conforming to `MessageResponse`, `401 AUTH_TOKEN_INVALID`, `422 VALIDATION_ERROR`) against `specs/openapi.yaml` in `backend/tests/contract/test_batch_anomaly_openapi.py`
- [x] T015 [P] [US2] Write unit tests in `backend/tests/unit/test_cloud_tasks_and_gcs.py` covering: (1) `batch_key(batch_id)` (`{uuid}.batch.json`) validation in `_KEY_PATTERN` and `_media_type(key)` returning `"application/json"` for `.batch.json` keys in `GCSStorageProvider`, (2) `LocalStorageProvider` and mocked `GCSStorageProvider` `save`/`read`/`delete` round-trip for `{batch_id}.batch.json`, and (3) `LocalTaskDispatcher.dispatch_batch_evaluation` scheduling `batch_anomaly_service.process_batch_evaluation` on `BackgroundTasks` vs. `CloudTasksDispatcher.dispatch_batch_evaluation` creating an OIDC-authenticated HTTP `POST` task targeting `{CLOUD_TASKS_HANDLER_URL}/api/v1/internal/tasks/batch-evaluations/{batch_id}`

### Implementation for User Story 2 (Green & Refactor Phase)

- [x] T016 [P] [US2] Extend `backend/app/services/storage_service.py` with `batch_key(batch_id: uuid.UUID) -> str` (`f"{batch_id}.batch.json"`), update `_KEY_PATTERN` to `re.compile(rf"{_UUID}\.(csv|xlsx|export\.xlsx|batch\.json)")`, and update `_media_type(key: str) -> str` to return `"application/json"` when `key.endswith(".json")`
- [x] T017 [US2] Extend `TaskDispatcher` protocol, `LocalTaskDispatcher`, and `CloudTasksDispatcher` in `backend/app/services/task_dispatcher.py` with `BATCH_TASK_PATH_TEMPLATE = "/api/v1/internal/tasks/batch-evaluations/{batch_id}"` and `async def dispatch_batch_evaluation(self, batch_id: uuid.UUID, background_tasks: BackgroundTasks) -> None` (invoking `batch_anomaly_service.process_batch_evaluation` in `LocalTaskDispatcher` and `_create_batch_task` in `CloudTasksDispatcher`), and implement `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` (`operation_id="executeBatchEvaluationTask"`, `response_model=MessageResponse`, guarded by `verify_cloud_tasks_oidc_token`, invoking `await batch_anomaly_service.process_batch_evaluation(batch_id, raise_on_claim_error=True)` and returning `MessageResponse(message="Batch evaluation task processed.")`) in `backend/app/api/v1/endpoints/tasks.py`

**Checkpoint**: User Stories 1 AND 2 are complete — cloud storage (`{uuid}.batch.json`), `TaskDispatcher.dispatch_batch_evaluation`, and the OIDC-verified `/api/v1/internal/tasks/batch-evaluations/{batch_id}` worker route are operational and verified with mocked GCP fixtures.

---

## Phase 5: User Story 3 - Intelligent Batch Financial Anomaly Detection & Risk Scoring (Priority: P3)

**Goal**: Implement the full vertical slice for Intelligent Financial Transaction Batch Anomaly Detection (`batch_anomaly_service.py`, `POST /api/v1/batches`, `GET /api/v1/batches`, `GET /api/v1/batches/{batch_id}`, `10/hr/IP` rate limiting, 2 preloaded demo sample batch evaluations, and `BatchAnomalyPanel.tsx` in the React workspace), executing deterministic statistical/rule-based pre-scoring across all 5 categories (`AMOUNT_OUTLIER`, `DUPLICATE_TRANSACTION`, `ROUND_NUMBER_SPIKE`, `THRESHOLD_SPLITTING`, `SUSPICIOUS_DESCRIPTION_OR_INJECTION`), enriching via Vertex AI Gemini 2.5 Flash (`temperature=0.0`, 3-attempt exponential backoff, and graceful degradation to `DETERMINISTIC_FALLBACK`), strictly clamping `batch_risk_score` to `[0.0, 100.0]` and `confidence_score` to `[0.0, 1.0]`, and reconciling 100% of quantitative totals against the submitted batch.

**Independent Test**: Submit a batch of financial transactions via `POST /api/v1/batches` (`sync=true` and `sync=false`); verify `201 Created` (`sync=true`) and `202 Accepted` (`sync=false`) return a schema-valid `TransactionBatchEvaluationResponse` with `batch_risk_score` clamped in `[0.0, 100.0]` and each flagged entry's `confidence_score` clamped in `[0.0, 1.0]`, severity (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`), and plain-English `audit_flags` + `explanation`; verify simulated Vertex AI timeouts/errors trigger 3 exponential backoff attempts and degrade gracefully to `evaluation_mode="DETERMINISTIC_FALLBACK"` (`is_fallback=True`); verify `GET /api/v1/batches` seeds and returns 2 sample batch evaluations for demo sessions (`is_demo=True`) while enforcing strict tenant isolation (`404 BATCH_EVALUATION_NOT_FOUND`) on `GET /api/v1/batches/{batch_id}`; verify `BatchAnomalyPanel` renders in the workspace and passes Vitest tests.

### Tests for User Story 3 (Red Phase - Write First & Verify Fail) ⚠️

- [x] T018 [P] [US3] Write contract tests in `backend/tests/contract/test_batch_anomaly_openapi.py` validating `POST /api/v1/batches` (`201 Created`, `202 Accepted` when `sync=false`, `401`, `422 VALIDATION_ERROR` on empty/`>1000` items/bad currency, `429 BATCH_EVALUATION_RATE_LIMITED` with `Retry-After`), `GET /api/v1/batches` (`200 OK` `TransactionBatchEvaluationListResponse`, `401`), `GET /api/v1/batches/{batch_id}` (`200 OK` `TransactionBatchEvaluationResponse`, `401`, `404 BATCH_EVALUATION_NOT_FOUND`, `422`), and all 7 Feature 004 component schemas (`HealthResponse`, `TransactionItemInput`, `TransactionBatchCreateRequest`, `FlaggedTransactionAnomalyResponse`, `TransactionBatchEvaluationSummaryResponse`, `TransactionBatchEvaluationResponse`, `TransactionBatchEvaluationListResponse`) plus whole-API parity against `specs/openapi.yaml` and `specs/004-automated-cloud-delivery-anomaly-detection/contracts/openapi.yaml`
- [x] T019 [P] [US3] Write unit tests in `backend/tests/unit/test_batch_anomaly_service.py` covering: (1) deterministic detection across all 5 categories (`AMOUNT_OUTLIER` on upper tail only via Modified Z-Score `M_i > 3.5` / standard `Z_i > 3.0` / Tukey upper IQR fence `x_i > Q_3 + 1.5 * IQR`; `DUPLICATE_TRANSACTION` on matching `(counterparty.lower(), round(abs(amount), 2), date_part)`; `ROUND_NUMBER_SPIKE` on `>= 10,000` multiples of `1,000` exceeding `2x` median; `THRESHOLD_SPLITTING` on same-counterparty entries within 24h sitting at `85%–99.9%` of `$5,000`/`$10,000`/`$25,000` whose sum exceeds the threshold; and `SUSPICIOUS_DESCRIPTION_OR_INJECTION` on formula prefixes `=`, `+`, `-`, `@` or high-risk keywords `"override"`, `"urgent wire"`, `"bypass approval"`, `"off-ledger"`, `"cash advance"`, `"split invoice"` with formula neutralization), (2) clean batch evaluation returning `0` anomalies, `batch_risk_score == 0.0`, and `risk_tier == "LOW"`, (3) `clamp_batch_risk_score` clamping negative/`>100.0` LLM scores to `[0.0, 100.0]`, flooring reconciled `batch_risk_score` at the deterministic baseline score, and `clamp_confidence_score` clamping negative/`>1.0` LLM confidence scores to `[0.0, 1.0]`, (4) mocked Vertex AI (`VertexAIBatchAdvisor`) enrichment (`evaluation_mode="INTELLIGENT"`, `is_fallback=False`) reconciling `total_transactions`, `total_monetary_volume`, `total_anomalous_exposure`, and `anomaly_count` 1:1 against deterministic calculations, and (5) 3-attempt bounded exponential backoff on transient `429`/`503`/timeout failures degrading gracefully to `DETERMINISTIC_FALLBACK` (`is_fallback=True`, `model_name="deterministic-fallback-v1"`)
- [x] T020 [P] [US3] Write integration tests in `backend/tests/integration/test_batch_endpoints.py` covering: (1) synchronous `POST /api/v1/batches` (`sync=true` -> `201 Created`) persisting `TransactionBatchEvaluation` and ordered `FlaggedTransactionAnomaly` rows, (2) asynchronous `POST /api/v1/batches` (`sync=false` -> `202 Accepted`) saving `{batch_id}.batch.json`, executing via `TaskDispatcher` / `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`, and deleting `{batch_id}.batch.json` upon `COMPLETED`, (3) demo user (`is_demo=True`) listing and retrieving the 2 preloaded sample batch evaluations (`is_sample=True`) while standard users (`is_demo=False`) only see their own batches, (4) cross-tenant BOLA protection returning `404 BATCH_EVALUATION_NOT_FOUND` on `GET /api/v1/batches/{batch_id}`, and (5) `10/hr/IP` rate limiting on `POST /api/v1/batches` returning `429 BATCH_EVALUATION_RATE_LIMITED` with `Retry-After` header

### Implementation for User Story 3 (Green & Refactor Phase)

- [x] T021 [P] [US3] Implement `BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS = 3600` and `enforce_batch_evaluation_rate_limit(request: Request)` dependency (`BATCH_EVALUATION_RATE_LIMIT_PER_HOUR=10` req/hour/IP, raising `429 BATCH_EVALUATION_RATE_LIMITED` with `Retry-After` header) in `backend/app/core/rate_limit.py` and initialize `app.state.batch_evaluation_rate_limiter` in `backend/app/main.py`
- [x] T022 [US3] Implement `backend/app/services/batch_anomaly_service.py` with: (1) `BATCH_ANOMALY_SYSTEM_PROMPT` (`vertex-prompt-engineer`), `LLMTransactionEnrichment`, and `LLMBatchEvaluationSynthesis` schemas, (2) deterministic statistical/rule-based pre-scorer across all 5 `TransactionAnomalyCategory` classes with OWASP formula prefix neutralization (`'` prepended to `=`, `+`, `-`, `@` on `transaction_id`, `counterparty`, `category`, `description`), (3) `VertexAIBatchAdvisor` (`google-genai` / `google-cloud-aiplatform` compatible adapter with injectable client factory, `15.0s` timeout, and 3-attempt exponential backoff with jitter), (4) post-inference clamping (`[0.0, 100.0]` for `batch_risk_score`, `[0.0, 1.0]` for `confidence_score`), risk tier derivation (`LOW`, `MODERATE`, `ELEVATED`, `CRITICAL`), and 1:1 quantitative reconciliation, (5) `ensure_demo_sample_batches(session)` seeding 2 deterministic read-only sample batch evaluations (`is_sample=True`, `user_id=None`, UUIDv5 IDs with `ON CONFLICT DO NOTHING`) for `is_demo=True` users, and (6) `create_batch_evaluation`, `process_batch_evaluation(batch_id, *, raise_on_claim_error: bool = False)`, `list_batch_evaluations_for_user`, and `get_batch_evaluation_for_user` (using `selectinload(TransactionBatchEvaluation.anomalies)` to prevent `MissingGreenlet` per `fastapi-async-review`)
- [x] T023 [US3] Implement `POST /api/v1/batches` (`operation_id="createTransactionBatchEvaluation"`, returning `201 Created` when `sync=True` and `202 Accepted` when `sync=False`, guarded by `enforce_batch_evaluation_rate_limit`), `GET /api/v1/batches` (`operation_id="listTransactionBatchEvaluations"`, `response_model=TransactionBatchEvaluationListResponse`), and `GET /api/v1/batches/{batch_id}` (`operation_id="getTransactionBatchEvaluation"`, `response_model=TransactionBatchEvaluationResponse`) in `backend/app/api/v1/endpoints/batches.py`, and mount `batches.router` in `backend/app/api/v1/router.py`
- [x] T024 [P] [US3] Implement `createTransactionBatch`, `listTransactionBatches`, and `getTransactionBatch` API client functions in `frontend/src/services/batchApi.ts`
- [x] T025 [US3] Implement `BatchAnomalyPanel` component in `frontend/src/components/BatchAnomalyPanel.tsx` (allowing users to inspect preloaded demo batches or user-submitted batches, submit a preset or custom JSON transaction batch for synchronous/asynchronous evaluation, and inspect the clamped `batch_risk_score` gauge/badge, `risk_tier`, `evaluation_mode` / fallback indicator badge, `total_monetary_volume`, `total_anomalous_exposure`, and the table of `FlaggedTransactionAnomalyResponse` rows with severity badges, `[0.0, 1.0]` confidence bars, `audit_flags` pills, and plain-English `explanation`) and integrate it into `frontend/src/pages/WorkspacePage.tsx`
- [x] T026 [US3] Write frontend Vitest component and integration tests in `frontend/tests/WorkspaceBatchAnomalyFlow.test.tsx` verifying batch list loading (including demo sample batches), submitting a transaction batch via `BatchAnomalyPanel`, rendering `batch_risk_score`, `confidence_score`, `severity`, `audit_flags`, and the `DETERMINISTIC_FALLBACK` / `INTELLIGENT` attribution badge, and handling `422` / `429` error states

### Post-Phase 5 Hardening (Batch Prose Numeric Consistency Guard — `FR-010`)

- [x] T026a [US3] Write Red unit tests in `backend/tests/unit/test_batch_anomaly_service.py` verifying that `reconcile_batch_synthesis` and `evaluate_batch` validate all quantitative numerals in `LLMBatchEvaluationSynthesis.summary_narrative` and `LLMTransactionEnrichment.explanation` against the deterministic batch ground-truth allow-list (`total_transactions`, `total_monetary_volume`, `total_anomalous_exposure`, `anomaly_count`, `candidates_shown`, `batch_risk_score`, severity/category counts and `%` shares, exposure `%` of volume, batch `median`/`mad`/`mean`/`std`/`q1`/`q3`/`iqr`/upper `fence`, rule thresholds `3.5`/`7.0`/`3.0`/`6.0`/`1.5`/`2.0`/`1000`/`10000`/`5000`/`25000`/`85`/`99.9`/`4250`/`4995`/`8500`/`9990`/`21250`/`24975`/`24`, submitted transaction `row_index` and `abs(amount)`, deterministic and enriched `confidence_score` and `confidence_score * 100`, numerals in deterministic `explanation` and `audit_flags`, and non-formula token numerals in `batch_name`, `transaction_id`, `counterparty`, and `transaction_timestamp`), raising `AdvisorUnavailableError` and falling back to `DETERMINISTIC_FALLBACK` when an unverified number appears in either `summary_narrative` or any candidate's `explanation` while accepting valid grounded figures (including suffix-scaled `$171.8K`, written-precision matches, and `EXEMPT_PROSE_FIGURES`)
- [x] T026b [US3] Implement `batch_ground_truth_figures` and `_validate_batch_prose_numerals` in `backend/app/services/batch_anomaly_service.py` (reusing `_prose_figures`, `_is_audit_figure`, `_numerals`, `_SOURCE_NUMERAL_PATTERN`, and `EXEMPT_PROSE_FIGURES` from `backend/app/services/executive_report_service.py`) and wire it into `reconcile_batch_synthesis` so any unverified numeral in `synthesis.summary_narrative` or an enriched finding's `enrichment.explanation` raises `AdvisorUnavailableError` and triggers `DETERMINISTIC_FALLBACK` per `FR-010`

**Checkpoint**: All 3 user stories (`US1`, `US2`, `US3`) are complete and independently functional across backend, CI/CD workflows, and React frontend.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Enforce Constitution Principles I, II, III, V, and VI quality gates across the full stack and verify end-to-end compliance with `quickstart.md`, `specs/domain.md`, and `specs/openapi.yaml`.

- [ ] T027 [P] Verify 100% OpenAPI 3.1 schema parity across FastAPI generated `/openapi.json`, `specs/004-automated-cloud-delivery-anomaly-detection/contracts/openapi.yaml` (byte-identical to `specs/openapi.yaml`), `specs/003-executive-reporting-engine/contracts/openapi.yaml`, `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml`, and `specs/001-auth-and-demo-session/contracts/openapi.yaml` across all 4 contract test suites (`test_auth_openapi.py`, `test_audits_openapi.py`, `test_executive_reporting_openapi.py`, `test_batch_anomaly_openapi.py`)
- [ ] T028 [P] Execute backend static analysis and formatting gates (`ruff check .`, `ruff format --check .`, `mypy app tests`) and resolve any findings across `backend/app/` and `backend/tests/`
- [ ] T029 [P] Execute frontend static analysis, type-check, and test gates (`npm run lint`, `npx tsc --noEmit`, `npx vitest run`) and resolve any findings across `frontend/src/` and `frontend/tests/`
- [ ] T030 Execute full `pytest --cov=app --cov-report=term-missing` suite (`unit`, `contract`, `integration`), verify loopback standard compliance (`http://localhost:8000` in prose/quickstart vs. `127.0.0.1` in tests/CI service containers/runtime configs), and validate all end-to-end scenarios documented in `specs/004-automated-cloud-delivery-anomaly-detection/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

```mermaid
flowchart TD
    P1["Phase 1: Setup (T001–T002)"] --> P2["Phase 2: Foundational (T003–T008)"]
    P2 --> US1["Phase 3: US1 - CI/CD Pipelines & Readiness Probe (P1 MVP) (T009–T013)"]
    P2 --> US2["Phase 4: US2 - Async Cloud Tasks & Batch Storage (P2) (T014–T017)"]
    US2 --> US3["Phase 5: US3 - Intelligent Batch Anomaly Detection & UI (P3) (T018–T026b)"]
    US1 --> P6["Phase 6: Polish & Verification (T027–T030)"]
    US3 --> P6
```

### User Story Dependencies

- **User Story 1 (P1 — Automated Quality Verification & Continuous Cloud Delivery)**: Depends only on **Phase 2 (Foundational)**. Delivers `GET /api/v1/health`, `.github/workflows/ci.yml`, and `.github/workflows/cd.yml` along with contract and YAML workflow verification suites.
- **User Story 2 (P2 — Scalable Cloud Runtime, Artifact Storage & Asynchronous Workload Queuing)**: Depends on **Phase 2 (Foundational)**. Extends `StorageProvider` (`{batch_id}.batch.json`), `TaskDispatcher` (`dispatch_batch_evaluation`), and `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` OIDC worker execution.
- **User Story 3 (P3 — Intelligent Batch Financial Anomaly Detection & Risk Scoring)**: Depends on **Phase 2 (Foundational)** and **User Story 2** (for `sync=false` async storage/dispatch integration). Delivers `batch_anomaly_service.py`, `POST /api/v1/batches`, `GET /api/v1/batches`, `GET /api/v1/batches/{batch_id}`, `10/hr/IP` rate limiting, demo sample batch seeding, and `BatchAnomalyPanel.tsx`.

### Parallel Opportunities

- **Phase 1 (Setup)**: `T001` (`backend/pyproject.toml`) and `T002` (`.env.example`) operate on separate files and can run in parallel.
- **Phase 2 (Foundational)**: `T004` (`exceptions.py` + `test_executive_reporting_openapi.py`), `T007` (`backend/app/schemas/batch.py`), and `T008` (`frontend/src/types/batch.ts`) operate on independent files and can run in parallel alongside `T003` and `T005`–`T006`.
- **Phase 3 (US1)**: Red-phase tests `T009` and `T010` can run in parallel; `T011` (`health.py`), `T012` (`.github/workflows/ci.yml`), and `T013` (`.github/workflows/cd.yml`) operate on separate files and can run in parallel.
- **Phase 4 (US2)**: Red-phase tests `T014` and `T015` can run in parallel; `T016` (`storage_service.py`) and `T017` (`task_dispatcher.py` + `tasks.py`) can be developed modularly.
- **Phase 5 (US3)**: Red-phase tests `T018`, `T019`, and `T020` can be authored in parallel; `T021` (`rate_limit.py`) and `T024` (`frontend/src/services/batchApi.ts`) can run in parallel.

---

## Parallel Example: User Story 1 & User Story 3

```bash
# Launch all Red-Phase tests for User Story 1 in parallel:
Task: "T009 [P] [US1] Write contract tests validating GET /api/v1/health in backend/tests/contract/test_batch_anomaly_openapi.py"
Task: "T010 [P] [US1] Write unit tests for .github/workflows/ci.yml and .github/workflows/cd.yml in backend/tests/unit/test_cicd_workflows.py"

# Launch all Red-Phase tests for User Story 3 in parallel:
Task: "T018 [P] [US3] Write contract tests for /api/v1/batches* in backend/tests/contract/test_batch_anomaly_openapi.py"
Task: "T019 [P] [US3] Write unit tests for batch_anomaly_service.py in backend/tests/unit/test_batch_anomaly_service.py"
Task: "T020 [P] [US3] Write integration tests for /api/v1/batches* in backend/tests/integration/test_batch_endpoints.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 — Automated Quality & Keyless Cloud Delivery)

1. Complete **Phase 1: Setup** (`T001`–`T002`) and **Phase 2: Foundational** (`T003`–`T008`).
2. Complete **Phase 3: User Story 1** (`T009`–`T013`) following strict Red-Green-Refactor TDD and verify `GET /api/v1/health` and `.github/workflows/ci.yml` + `.github/workflows/cd.yml`.
3. **STOP and VALIDATE**: Verify User Story 1 independently via `pytest` and Quickstart Scenario 1.

### Incremental Delivery

1. Complete **Phase 4: User Story 2** (`T014`–`T017`) to activate `{batch_id}.batch.json` storage, `TaskDispatcher.dispatch_batch_evaluation`, and the OIDC-protected `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` worker endpoint.
2. Complete **Phase 5: User Story 3** (`T018`–`T026`) to deliver the deterministic + Vertex AI transaction batch anomaly detection engine, clamped risk/confidence scoring, REST endpoints (`/api/v1/batches*`), preloaded demo sample batches, and `BatchAnomalyPanel.tsx` in the React workspace.
3. Complete **Phase 6: Polish & Cross-Cutting Concerns** (`T027`–`T030`) to verify 100% OpenAPI 3.1 parity, coverage, and static analysis gates across backend and frontend.
