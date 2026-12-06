# Phase 0 Research: Automated Quality & Cloud Delivery Pipeline, Scalable Runtime & Intelligent Financial Anomaly Detection

**Feature**: `004-automated-cloud-delivery-anomaly-detection`  
**Branch**: `feature/004-ci-cd-cloud-deployment-vertex-ai`  
**Date**: 2026-11-09  
**Status**: Complete (All clarifications and technical decisions resolved)

---

## 1. Automated Quality Gates (`ci.yml`) & Keyless Cloud Delivery Pipeline (`cd.yml`) (`FR-001`–`FR-004`)

- **Decision**:
  - **1. Continuous Integration Pipeline (`.github/workflows/ci.yml`)**:
    - Triggers on `pull_request` (targeting `main`) and `push` (to `main` and feature branches), with `concurrency: { group: ci-${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true }`.
    - **Security & Secret-Leak Job (`secret-scan`)**: Runs `gitleaks/gitleaks-action@v3` across the repository history/diff to enforce Constitution Principle V (*Zero Hardcoded Secrets*).
    - **Backend Quality, Type-Check & Test Job (`backend-ci`)**:
      - Provisions Python `3.12`, `uv` (`astral-sh/setup-uv`), and a service container `postgres:16-alpine` bound on `127.0.0.1:5432`.
      - Installs locked dependencies (`uv sync --frozen --extra dev`).
      - Runs mandatory static gates: `ruff check .`, `ruff format --check .`, and `mypy app tests`.
      - Applies Alembic migrations (`alembic upgrade head`) against the ephemeral test database and executes the full `pytest` suite (`pytest --cov=app --cov-report=term-missing --cov-report=xml`) verifying contract parity (`specs/openapi.yaml`), unit logic, and integration flows.
    - **Frontend Quality, Type-Check & Test Job (`frontend-ci`)**:
      - Provisions Node.js `22` (`>= 22.12`, `actions/setup-node@v5` with `npm` cache).
      - Runs `npm ci`, `npm run lint` (`eslint`), `npx tsc --noEmit`, `npx vitest run`, and `npm run build` to verify production bundle integrity.
  - **2. Continuous Delivery Pipeline (`.github/workflows/cd.yml`)**:
    - Triggers on `workflow_run` (after `CI` completes with `conclusion == 'success'` on a `push` to `main`) and `workflow_dispatch` (on `main`, per Clarification #2), serialized via `concurrency: { group: cd-production, cancel-in-progress: false }` so concurrent merges never interleave deployments (Edge Case #2).
    - **Keyless GCP Authentication via Workload Identity Federation (`FR-003`)**:
      - Uses `permissions: { contents: read, id-token: write }`.
      - Authenticates via `google-github-actions/auth@v3` using `workload_identity_provider` (`projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github-pool/providers/github-provider`) and `service_account` (`quantis-deployer@${GCP_PROJECT_ID}.iam.gserviceaccount.com`), restricted by attribute condition `assertion.repository == 'Jos3Vitor34/quantis-cloud' && assertion.ref == 'refs/heads/main'`. Zero static JSON service account keys are stored anywhere in GitHub Secrets.
    - **Multi-Stage Docker Build & Artifact Registry Push (`FR-002`, `NFR-004`)**:
      - Builds `backend/Dockerfile` (`quantis-api`) and `frontend/Dockerfile` (`quantis-web`) tagged with `${GITHUB_SHA}` and pushes both to GCP Artifact Registry (`us-central1-docker.pkg.dev/${GCP_PROJECT_ID}/quantis-repo/`).
      - Artifact Registry enforces a cleanup policy retaining only the **2 most recent images** per service to comply with Constitution Principle VI (`< $10/month` FinOps ceiling).
    - **Zero-Downtime Rolling Deployment & Readiness + Smoke Check Gate (`FR-002`, `FR-004`, Clarification #4)**:
      - Runs `alembic upgrade head` against Neon Serverless PostgreSQL (`DATABASE_URL` injected from GCP Secret Manager).
      - Deploys the candidate revision of `quantis-api` (and `quantis-web`) to Cloud Run (`us-central1`, `min-instances=0`, `max-instances=2`) with `--no-traffic` and a revision tag `candidate-${GITHUB_SHA::7}`.
      - Executes an automated post-deployment smoke verification (`curl --fail --retry 5 --retry-delay 3`) against the candidate revision URL's health endpoint (`GET /api/v1/health` returning `200 OK` `{"status": "ok", "service": "quantis-api", "version": "0.1.0"}`) and `quantis-web` root (`200 OK`).
      - **Traffic Migration or Automatic Preservation**: Only after both startup/readiness probes and the smoke check succeed does the workflow run `gcloud run services update-traffic --to-latest` to shift 100% of live traffic with zero dropped requests. If the smoke check fails, the pipeline aborts immediately, keeping 100% of live traffic on the previous healthy revision (`SC-002`).
- **Rationale**:
  - Satisfies `FR-001`–`FR-004`, `SC-001`–`SC-002`, Clarification #2, and Clarification #4 while adhering strictly to `gcp-infra-iam-spec` and Constitution Principles I, V, and VI.
- **Alternatives Considered**:
  - **Deploying directly with `gcloud run deploy` (100% immediate traffic) before running smoke tests**: Rejected because an application-level configuration error could briefly serve `500` errors to live users before rollback completes. Deploying with `--no-traffic` and shifting traffic after the smoke check guarantees 100% traffic continuity (`NFR-001`).
  - **Storing a static `GCP_SA_KEY` JSON secret in GitHub Actions**: Strictly forbidden by `FR-003` and Constitution Principle V (*Zero Hardcoded Secrets*).

---

## 2. Dedicated Health Check Endpoint (`GET /api/v1/health`) for Cloud Run Readiness & CD Smoke Verification (`FR-004`)

- **Decision**:
  - Expose `GET /api/v1/health` (`operationId: getServiceHealth`, tag: `system`, no authentication required) returning `200 OK` with `HealthResponse`:
    ```json
    {
      "status": "ok",
      "service": "quantis-api",
      "environment": "local",
      "version": "0.1.0"
    }
    ```
  - Cloud Run startup/liveness probes and the CD workflow's post-deployment smoke check query `GET /api/v1/health` to confirm that the FastAPI ASGI lifespan, settings validation (`reject_local_env_on_cloud_run`, `reject_weak_secret_in_deployed_envs`), and router registration succeeded before migrating live traffic.
- **Rationale**:
  - Provides a fast (`< 5ms`), unauthenticated, deterministic health probe that does not wake or exhaust Neon Serverless PostgreSQL compute connections on frequent container health checks (preserving Neon Free Tier compute hours under Principle VI).
- **Alternatives Considered**:
  - **Running a `SELECT 1` database query on every health probe**: Rejected because Cloud Run startup/liveness probes would prevent Neon Serverless PostgreSQL from scaling to zero when idle.

---

## 3. Deterministic Baseline + Vertex AI Batch Financial Anomaly Detection & Clamped Risk Scoring (`FR-008`–`FR-011`)

- **Decision**:
  - **1. Full Vertical Slice Workflow (`Clarification #1`, `Clarification #3`, `Clarification #5`)**:
    - **Endpoints**:
      - `POST /api/v1/batches` (`operationId: createTransactionBatchEvaluation`): Accepts a `TransactionBatchCreateRequest` (`batch_name`, `currency`, `sync`, and `transactions` list of `1..1,000` `TransactionItemInput` objects).
        - When `sync = true` (default for interactive workspace batches up to `1,000` entries), evaluates the batch off the event loop (`asyncio.to_thread` guarded by `report_worker_slot()`), persists `TransactionBatchEvaluation` (`status = "COMPLETED"`) and its `FlaggedTransactionAnomaly` records, and returns `201 Created` (`TransactionBatchEvaluationResponse`).
        - When `sync = false`, persists `TransactionBatchEvaluation` (`status = "QUEUED"`) along with the raw batch payload in `StorageProvider` (`{batch_id}.batch.json`), dispatches asynchronous evaluation via `TaskDispatcher.dispatch_batch_evaluation(batch_id, background_tasks)` (Cloud Tasks OIDC worker `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` in `ENV=production`, or `BackgroundTasks` in `ENV=local`), and returns `202 Accepted` (`TransactionBatchEvaluationResponse`).
      - `GET /api/v1/batches` (`operationId: listTransactionBatchEvaluations`): Lists tenant-scoped batch evaluations ordered newest first (including 2 preloaded read-only sample batch evaluations where `is_sample = true` for `is_demo = true` recruiter demo sessions).
      - `GET /api/v1/batches/{batch_id}` (`operationId: getTransactionBatchEvaluation`): Retrieves a specific `TransactionBatchEvaluationResponse` and its ordered `FlaggedTransactionAnomaly` list, enforcing strict tenant isolation (`404 BATCH_EVALUATION_NOT_FOUND` on unknown or cross-tenant IDs).
      - `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}` (`operationId: executeBatchEvaluationTask`): OIDC-authenticated Google Cloud Tasks worker endpoint that executes queued asynchronous batch evaluations idempotently.
  - **2. Two-Stage Evaluation Architecture (`Deterministic Baseline -> Intelligent Enrichment -> Clamped Reconciliation`)**:
    - **Stage A — Deterministic Statistical & Rule-Based Pre-Scorer (`batch_anomaly_service.py`)**:
      - Operates 100% deterministically in Python/NumPy over the submitted `transactions` (`1..1,000` entries):
        1. **`AMOUNT_OUTLIER`**: Flags transactions whose absolute monetary `amount` ($x_i = |\text{amount}_i|$) exceeds the batch's upper-tail Modified Z-Score ($M_i = \frac{0.6745 \times (x_i - \text{median})}{\text{MAD}} > 3.5$ when $\text{MAD} > 0$, or upper-tail standard $Z_i = \frac{x_i - \mu}{\sigma} > 3.0$ when $\text{MAD} == 0$ and $\sigma > 0$) OR Tukey's upper IQR fence ($x_i > Q_3 + 1.5 \times \text{IQR}$ when $n \ge 4$ and $\text{IQR} > 0$). Only upper-tail deviations are flagged (`HIGH` at `0.85` confidence when $M_i > 7.0$ or $Z_i > 6.0$, `MEDIUM` at `0.75` confidence when $3.5 < M_i \le 7.0$ or $3.0 < Z_i \le 6.0$, and `LOW` at `0.60` confidence when exceeding only Tukey's upper fence), ensuring small fees, zero-dollar adjustments, or low-value refunds below the median are never misclassified as high-exposure outliers.
        2. **`DUPLICATE_TRANSACTION`**: Flags transactions that share an identical `(counterparty.lower(), round(abs(amount), 2), date_part)` tuple with an earlier entry in the batch (double-billing / duplicate disbursement indicator).
        3. **`ROUND_NUMBER_SPIKE` / `THRESHOLD_SPLITTING`**: Flags high-value round-dollar disbursements ($\ge \$10,000$ exact multiples of $\$1,000$ exceeding $2\times$ the batch median) or multiple transactions to the same counterparty within 24 hours whose individual amounts sit just below common approval thresholds ($85\%\text{–}99.9\%$ of $\$5,000$, $\$10,000$, or $\$25,000$) while their combined sum exceeds the threshold.
        4. **`SUSPICIOUS_DESCRIPTION_OR_INJECTION`**: Flags transactions whose `description` or `counterparty` contains executable spreadsheet formula prefixes (`=`, `+`, `-`, `@` per Feature 002 sanitizer rules, which are also neutralized before persistence) or high-risk audit keywords (`"override"`, `"urgent wire"`, `"bypass approval"`, `"off-ledger"`, `"cash advance"`, `"split invoice"`).
      - Computes deterministic baseline metrics for each flagged candidate:
        - `baseline_severity` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`),
        - `baseline_confidence` clamped strictly to `[0.0, 1.0]` (`0.95` for formula injection/exact duplicate, `0.85` for extreme upper-tail Z-score outlier $> 2\times$ cutoff, `0.78` for threshold splitting, `0.75` for moderate upper-tail Z-score outlier, `0.70` for round-number spike or high-risk keyword, and `0.60` for Tukey-upper-fence-only outlier),
        - `baseline_flags` (list of human-readable deterministic audit flag strings), and
        - `deterministic_batch_risk_score` clamped strictly to `[0.0, 100.0]` (`0.0` when 0 anomalies are detected; otherwise a bounded severity-weighted formula: $\min(100.0, \text{round}(\sum w_s + 25.0 \times \frac{\text{anomalous\_exposure}}{\text{total\_monetary\_volume}}, 2))$ where $w_{\text{CRITICAL}}=25$, $w_{\text{HIGH}}=15$, $w_{\text{MEDIUM}}=8$, $w_{\text{LOW}}=3$).
    - **Stage B — Vertex AI Intelligent Risk Scoring & Audit Flag Enrichment (`FR-009`, `FR-011`)**:
      - Uses a unified Vertex AI adapter (`VertexAIBatchAdvisor`) supporting `google-genai` / `google-cloud-aiplatform` Vertex AI Gemini (`settings.VERTEX_MODEL_NAME = "gemini-4-hydrogen"`, `settings.GCP_LOCATION = "global"` — served from `global` and `us`/`eu` multi-regions, not `us-central1`; `temperature=0.0` passed for legacy compatibility while Gemini 4 Hydrogen fixes `temperature=1.0`; `top_p=0.95`, `max_output_tokens=8192`, `ThinkingConfig(thinking_level=ThinkingLevel.LOW)` for `gemini-4*` models since Gemini 4 always thinks and rejects `thinking_budget` and `MINIMAL` with HTTP `400`, keeping `ThinkingConfig(thinking_budget=0)` for legacy `flash` models; `response_mime_type="application/json"`, `response_schema=LLMBatchEvaluationSynthesis`). Live Ruling 3 benchmarks on `quantis-cloud-jvf` (`global`, `2026-12-06`) passed `3/3` batches on attempt 1 with `0` refused numeral-guard figures: 2 candidates (`9.46s`, `455+733=1188` tokens), 5 candidates (`17.91s`, `1111+1254=2365` tokens), and 15 candidates (`25.43s`, `2798+795=3593` tokens), motivating `VERTEX_TIMEOUT_SECONDS=35.0` and `max_output_tokens=8192` (at ~$0.022/batch uncached, well within the `< $10/month` FinOps ceiling `NFR-004`).
      - Passes only the sanitized batch summary and up to the `15` gravest deterministic candidate entries (`PROMPT_CANDIDATES_LIMIT = 15`, never untrusted descriptions or raw formula strings; clean batches with `0` candidates skip Vertex AI immediately) to Vertex AI with a `35.0s` timeout and bounded exponential backoff (`3` attempts on `429`/`503`/`504`/timeout).
      - **Stage C — Post-Inference Clamping, Deterministic Floor & 1:1 Reconciliation (`FR-010`)**:
        - Pydantic v2 validators and service reconciliation clamp `batch_risk_score` to `[0.0, 100.0]` and floor it at `deterministic_batch_risk_score` ($\max(\text{deterministic\_batch\_risk\_score}, \text{clamp}(s, 0.0, 100.0))$) so the model may elevate batch risk but never downgrade a batch below its deterministic rule severity; each entry's `confidence_score` is clamped to `[0.0, 1.0]`.
        - Reconciles `total_transactions`, `total_monetary_volume`, `total_anomalous_exposure`, and `anomaly_count` 100% against the deterministic calculations so the LLM can never invent transaction IDs, drop deterministic findings, downgrade candidate severities, or misstate dollar totals.
        - Validates all quantitative numerals appearing in the model's `summary_narrative`, enriched candidate `explanation` prose, and surviving model-supplied `audit_flags` strings against the batch's deterministic ground-truth allow-list (reusing Feature 003's written-precision numeral guard `_prose_figures` / `_is_audit_figure` from `executive_report_service.py`), using post-reconciliation severity/category counts (`reconciled.anomalies` plus all-matched `candidate.categories`), the derived batch anomaly rate (`anomaly_count * 100.0 / total_transactions` and its clean complement), candidate `%` shares of volume/exposure and median multiples, risk tier floor thresholds (`20.0`, `50.0`, `75.0`), batch amount `min`/`max` + distribution statistics, and restricting candidate `row_index`, `abs(amount)`, and identifier token exemptions strictly to flagged `baseline.anomalies` while excluding model-generated `reconciled.batch_risk_score` and enriched `confidence_score` from self-authorizing unrelated prose figures; any unverified numeral raises `AdvisorUnavailableError` and triggers deterministic fallback.
        - If Vertex AI is disabled (`VERTEX_AI_ENABLED=false` in `ENV=local`/CI) or fails after 3 retries, the service returns the deterministic baseline assessment with `evaluation_mode = "DETERMINISTIC_FALLBACK"` and `is_fallback = true`.
- **Rationale**:
  - Satisfies `FR-008`–`FR-011`, `SC-004`, Clarification #1, Clarification #3, and Clarification #5 while maintaining 100% mathematical determinism (Constitution Principle II) and offline testability.
- **Alternatives Considered**:
  - **Delegating raw transaction math to the LLM without a deterministic baseline**: Rejected by Clarification #5 and Constitution Principle II.

---

## 4. SDK Alignment (`google-genai` & `google-cloud-aiplatform`) & Pytest Mocking Strategy

- **Decision**:
  - Feature 003 already installed `google-genai>=1.0.0,<2`, `google-cloud-storage>=2.18.0,<4`, `google-cloud-tasks>=2.16.0,<3`, and `google-auth>=2.35.0,<3`.
  - To satisfy the Feature 004 technical blueprint while preserving 100% compatibility with Feature 003 and fast local execution on Windows/Linux:
    - Include `google-cloud-aiplatform>=1.70.0,<2` in `backend/pyproject.toml` (with a `[[tool.mypy.overrides]]` entry for `google.cloud.aiplatform.*` / `vertexai.*` if needed) alongside `google-genai`, and provide clean injectable client factories in `batch_anomaly_service.py`, `storage_service.py`, and `task_dispatcher.py` so `pytest` unit and integration fixtures can mock GCS, Cloud Tasks, and Vertex AI deterministically without network I/O or gRPC C-extension blocking on Windows.
- **Rationale**:
  - Ensures full compliance with both the Constitution (`google-genai` SDK) and the Feature 004 blueprint (`google-cloud-aiplatform`), while keeping the test suite fast and 100% offline.

---

## 5. Feature-Scoped Contract Test Isolation (`test_executive_reporting_openapi.py` vs. `test_batch_anomaly_openapi.py`)

- **Decision**:
  - Following the established Quantis Cloud contract-test isolation pattern (`test_auth_openapi.py` -> Feature 001 contract; `test_audits_openapi.py` -> Feature 002 contract):
    - Scope `backend/tests/contract/test_executive_reporting_openapi.py` to validate the Feature 001 + 002 + 003 slice against `specs/003-executive-reporting-engine/contracts/openapi.yaml` (using subset checks `<=` for operations and schemas against `CANONICAL_SPEC` just like `test_audits_openapi.py`).
    - Create `backend/tests/contract/test_batch_anomaly_openapi.py` to validate the new Feature 004 endpoints (`GET /api/v1/health`, `POST /api/v1/batches`, `GET /api/v1/batches`, `GET /api/v1/batches/{batch_id}`, `POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`), schemas (`TransactionBatchCreateRequest`, `TransactionBatchEvaluationResponse`, `FlaggedTransactionAnomalyResponse`, `HealthResponse`, etc.), and whole-API 1:1 parity between FastAPI's generated `/openapi.json`, `specs/004-automated-cloud-delivery-anomaly-detection/contracts/openapi.yaml`, and `specs/openapi.yaml`.
- **Rationale**:
  - Guarantees that all existing 1,575 backend tests remain green while adding full contract verification for Feature 004.
