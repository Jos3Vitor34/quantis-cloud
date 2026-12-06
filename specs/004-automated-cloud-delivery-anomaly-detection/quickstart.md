# Quickstart & Validation Guide: Automated Quality & Cloud Delivery Pipeline, Scalable Runtime & Intelligent Financial Anomaly Detection

**Feature**: `004-automated-cloud-delivery-anomaly-detection`  
**Branch**: `feature/004-ci-cd-cloud-deployment-vertex-ai`  
**Canonical Contracts**: [data-model.md](./data-model.md) | [contracts/openapi.yaml](./contracts/openapi.yaml) | [specs/domain.md](../../specs/domain.md) | [specs/openapi.yaml](../../specs/openapi.yaml)

---

## 1. Prerequisites

- **Python**: `3.12+` (with `google-cloud-aiplatform`, `google-genai`, `google-cloud-storage`, `google-cloud-tasks`, `google-auth`, `pandas`, `numpy`, `openpyxl`, `pytest-cov`, and `python-multipart` installed in the project virtual environment)
- **Node.js**: `22+` (`>= 22.12`, for frontend TypeScript type-checking, linting, and Vitest component tests)
- **Docker & Docker Compose**: Required for local PostgreSQL 16 instance
- **Environment Configuration**: Verify `.env` in the repository root includes the Feature 004 batch anomaly evaluation and health check defaults (matching `.env.example`, using `127.0.0.1` for runtime loopback connections):
  - `ENV=local`
  - `DATABASE_URL=postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis`
  - `JWT_SECRET_KEY=<at-least-32-byte-random-secret>`
  - `BATCH_EVALUATION_RATE_LIMIT_PER_HOUR=10`
  - `VERTEX_AI_ENABLED=false` (defaults to `false` in `ENV=local` for deterministic offline fallback; set `true` with `GCP_PROJECT_ID` in cloud environments)
  - `GCP_PROJECT_ID=`
  - `GCP_LOCATION=global`
  - `VERTEX_MODEL_NAME=gemini-4-hydrogen`
  - `VERTEX_TIMEOUT_SECONDS=35.0`
  - `VERTEX_MAX_RETRIES=3`

---

## 2. Local Setup & Automated Quality Gate Commands

### 2.1 Start Local Database & Run Migrations

```powershell
# Start local PostgreSQL container
docker compose up -d postgres

# Apply Alembic migrations (including 0004_create_transaction_batch_evaluations)
cd backend
alembic upgrade head
```

### 2.2 Run Automated CI/TDD Test Suite & Static Analysis Gates (`US1`)

```powershell
# Run contract, unit, and integration tests with coverage tracking for Features 001, 002, 003 & 004
cd backend
pytest --cov=app --cov-report=term-missing -v

# Run mandatory Python code quality gates (Constitution Principle I)
ruff check .
ruff format --check .
mypy app tests
```

```powershell
# Run mandatory Frontend type-check, lint, and component test gates (Constitution Principle I)
cd ../frontend
npm run lint
npx tsc --noEmit
npx vitest run
```

---

## 3. End-to-End Validation Scenarios

Start the API server locally (`uvicorn app.main:app --reload --port 8000` inside `backend/`) and validate the 3 user stories against the [OpenAPI 3.1 Contract](./contracts/openapi.yaml).

### Scenario 1: Readiness Health Probe & CI/CD Smoke Verification (User Story 1 - P1)

1. **Query the Service Readiness Health Endpoint (`GET /api/v1/health`)**:
   ```powershell
   curl -i http://localhost:8000/api/v1/health
   ```
   - **Expected Outcome**: `200 OK` with `{"status": "ok", "service": "quantis-api", "environment": "local", "version": "0.1.0"}`.
2. **Validate `.github/workflows/ci.yml` & `.github/workflows/cd.yml`**:
   - Verify `.github/workflows/ci.yml` executes `ruff check`, `ruff format --check`, `mypy app tests`, `pytest --cov=app`, `eslint`, `tsc --noEmit`, and `vitest run`.
   - Verify `.github/workflows/cd.yml` authenticates via Workload Identity Federation (`google-github-actions/auth@v2` with zero static keys), builds multi-stage Docker images to Artifact Registry, deploys with `--no-traffic`, runs the post-deploy smoke probe against `/api/v1/health`, and shifts traffic via `gcloud run services update-traffic --to-latest`.

---

### Scenario 2: Intelligent Financial Transaction Batch Evaluation & Clamped Risk Scoring (User Story 3 - P3)

1. **Provision a 1-Click Recruiter Demo Session (`POST /api/v1/auth/demo`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/demo
   ```
   - Save the returned `access_token` as `<DEMO_TOKEN>`.
2. **List Preloaded Demo Transaction Batch Evaluations (`GET /api/v1/batches`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     http://localhost:8000/api/v1/batches
   ```
   - **Expected Outcome**: `200 OK` returning `TransactionBatchEvaluationListResponse` containing the 2 preloaded sample batch evaluations (`is_sample = true`).
3. **Submit a New Financial Transaction Batch for Anomaly Evaluation (`POST /api/v1/batches`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/batches `
     -H "Authorization: Bearer <DEMO_TOKEN>" `
     -H "Content-Type: application/json" `
     -d '{
       "batch_name": "Q4_2026_Wire_Disbursements_Batch",
       "currency": "USD",
       "sync": true,
       "transactions": [
         {"transaction_id": "TXN-001", "timestamp": "2026-10-15T09:00:00Z", "amount": 420.00, "counterparty": "Office Depot", "category": "Supplies", "description": "Standard stationery order"},
         {"transaction_id": "TXN-002", "timestamp": "2026-10-15T09:15:00Z", "amount": 480.00, "counterparty": "CloudHost Inc", "category": "Hosting", "description": "Monthly server hosting"},
         {"transaction_id": "TXN-003", "timestamp": "2026-10-15T09:30:00Z", "amount": 510.00, "counterparty": "Delta Airlines", "category": "Travel", "description": "Domestic flight booking"},
         {"transaction_id": "TXN-004", "timestamp": "2026-10-15T09:45:00Z", "amount": 395.00, "counterparty": "Staples", "category": "Supplies", "description": "Printer toner cartridges"},
         {"transaction_id": "TXN-005", "timestamp": "2026-10-15T10:00:00Z", "amount": 85000.00, "counterparty": "Offshore Advisory Ltd", "category": "Consulting", "description": "Urgent wire override bypass approval"},
         {"transaction_id": "TXN-006", "timestamp": "2026-10-15T10:00:00Z", "amount": 85000.00, "counterparty": "Offshore Advisory Ltd", "category": "Consulting", "description": "Duplicate wire disbursement"}
       ]
     }'
   ```
   - **Expected Outcome**: `201 Created` returning `TransactionBatchEvaluationResponse`:
     - `batch_risk_score`: Clamped strictly in `[0.0, 100.0]`.
     - `total_transactions`: `6`, `total_monetary_volume`: `171805.0`.
     - `anomalies`: Flags `TXN-005` (`AMOUNT_OUTLIER` / `SUSPICIOUS_DESCRIPTION_OR_INJECTION`) and `TXN-006` (`DUPLICATE_TRANSACTION`), each with `severity` (`CRITICAL`/`HIGH`), `confidence_score` clamped in `[0.0, 1.0]`, and non-empty `audit_flags` + plain-English `explanation`.

---

### Scenario 3: Asynchronous Queuing (`sync=false`), OIDC Worker & Tenant Isolation (User Story 2 - P2)

1. **Submit an Asynchronous Queued Batch Evaluation (`sync=false`)**:
   - Pass `"sync": false` to `POST /api/v1/batches`.
   - **Expected Outcome**: `202 Accepted` with `TransactionBatchEvaluationResponse`, followed by completion when polled via `GET /api/v1/batches/{batch_id}`.
2. **Verify Cross-Tenant Isolation (`404 BATCH_EVALUATION_NOT_FOUND`)**:
   - Register/login as a separate user and request `GET /api/v1/batches/<OTHER_BATCH_ID>`.
   - **Expected Outcome**: `404 Not Found` with `{"detail": "Transaction batch evaluation not found.", "error_code": "BATCH_EVALUATION_NOT_FOUND"}`.
3. **Verify OIDC Protection on Internal Batch Task Worker (`POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/internal/tasks/batch-evaluations/00000000-0000-4000-8000-000000000000
   ```
   - **Expected Outcome**: `401 Unauthorized` (`AUTH_TOKEN_INVALID`) when called without a valid GCP Service Account OIDC Bearer token.

---

### Scenario 4: Live Vertex AI Smoke Test (Ruling 3 — Before Enabling `VERTEX_AI_ENABLED=true`)

Run the live smoke test from `backend/` using Application Default Credentials (`gcloud auth application-default login`) against the default `Settings` model (`gemini-4-hydrogen` in `global`):

```powershell
cd backend
$env:PYTHONPATH="."
..\.venv\Scripts\python.exe scripts\vertex_smoke_test.py --project-id quantis-cloud-jvf
```

- **Expected Outcome**: All 3 batches (2 demo samples + 1 synthetic 15-candidate batch) complete in `INTELLIGENT` mode on attempt 1 within `35.0s` per attempt (`max_output_tokens=8192`), with `finish_reason=STOP` (`!= MAX_TOKENS`) and zero fallback triggers from `_validate_batch_prose_numerals`. Before switching production to `gemini-4-hydrogen` on Cloud Run (mandatory before Gemini 3.5/3.6/3.7 Flash retirement on 2027-01-28), update `VERTEX_MODEL_NAME=gemini-4-hydrogen` and `VERTEX_TIMEOUT_SECONDS=35.0` on `quantis-api`.
