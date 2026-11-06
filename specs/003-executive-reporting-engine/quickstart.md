# Quickstart & Validation Guide: Vertex AI Executive Financial Reporting, Highlighted Excel Export & Production Cloud Task Integration

**Feature**: `003-executive-reporting-engine`  
**Branch**: `feat/003-executive-reporting-export`  
**Canonical Contracts**: [data-model.md](./data-model.md) | [contracts/openapi.yaml](./contracts/openapi.yaml) | [specs/domain.md](../../specs/domain.md) | [specs/openapi.yaml](../../specs/openapi.yaml)

---

## 1. Prerequisites

- **Python**: `3.12+` (with `google-genai`, `google-cloud-storage`, `google-cloud-tasks`, `google-auth`, `pandas`, `numpy`, `openpyxl`, and `python-multipart` installed in the project virtual environment)
- **Node.js**: `20+` (for frontend TypeScript type-checking and workspace UI tests)
- **Docker & Docker Compose**: Required for local PostgreSQL 16 instance
- **Environment Configuration**: Verify `.env` in the repository root includes the Feature 003 reporting, export, and cloud orchestration defaults (matching `.env.example`, using `127.0.0.1` for runtime loopback connections):
  - `ENV=local`
  - `DATABASE_URL=postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis`
  - `JWT_SECRET_KEY=<at-least-32-byte-random-secret>`
  - `LOCAL_UPLOAD_DIR=/tmp/uploads` (or default OS temporary directory on Windows)
  - `AUDIT_WORKER_CONCURRENCY=1`
  - `AUDIT_REPORT_RATE_LIMIT_PER_HOUR=10`
  - `VERTEX_AI_ENABLED=false` (defaults to `false` in `ENV=local` for deterministic offline fallback; set `true` with `GCP_PROJECT_ID` in cloud environments)
  - `GCP_PROJECT_ID=`
  - `GCP_LOCATION=us-central1`
  - `VERTEX_MODEL_NAME=gemini-2.5-flash`
  - `VERTEX_TIMEOUT_SECONDS=15.0`
  - `VERTEX_MAX_RETRIES=3`
  - `GCS_UPLOAD_BUCKET=`
  - `GCS_SIGNED_URL_EXPIRE_SECONDS=900`
  - `CLOUD_TASKS_QUEUE_PATH=`
  - `CLOUD_TASKS_HANDLER_URL=`
  - `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL=`
  - `CLOUD_TASKS_OIDC_AUDIENCE=`

---

## 2. Local Setup & Test Execution Commands

### 2.1 Start Local Database & Run Migrations

```powershell
# Start local PostgreSQL container
docker compose up -d postgres

# Apply Alembic migrations (including 0003_add_executive_report_and_export_fields)
cd backend
alembic upgrade head
```

### 2.2 Run Automated TDD Test Suite & Static Analysis Gates

```powershell
# Run contract, unit, and integration tests for Features 001, 002 & 003
cd backend
pytest -v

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

### Scenario 1: Executive Financial Synthesis, Idempotent Caching & `force=true` Regeneration (User Story 1 - P1)

1. **Provision a 1-Click Recruiter Demo Session (`POST /api/v1/auth/demo`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/demo
   ```
   - Save the returned `access_token` as `<DEMO_TOKEN>`.
2. **List Demo Audits & Select a Seeded Sample Audit (`GET /api/v1/audits`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     http://localhost:8000/api/v1/audits
   ```
   - Copy the `id` of `Q3_2026_Accounts_Payable_Ledger.xlsx` as `<SAMPLE_JOB_ID>`.
3. **Generate & Retrieve the Executive Report (`GET /api/v1/audits/{job_id}/executive-report`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     "http://localhost:8000/api/v1/audits/<SAMPLE_JOB_ID>/executive-report"
   ```
   - **Expected Outcome**: `200 OK` returning `ExecutiveReportResponse`:
     - `executive_summary`: Coherent board-level narrative covering detected anomaly classes (`BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`).
     - `total_calculated_financial_exposure`: Deterministic positive USD sum reconciled against `amount_usd` outlier and duplicate rows.
     - `total_anomalies` and `severity_breakdown` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`): Match `AuditJob.metadata_summary` 1:1.
     - `key_patterns` and `priority_remediation_actions`: Structured items ordered by severity/priority.
4. **Verify Idempotent Cached Response (`force=false` default)**:
   - Repeat the same `GET http://localhost:8000/api/v1/audits/<SAMPLE_JOB_ID>/executive-report` request.
   - **Expected Outcome**: `200 OK` in `< 150ms` returning the identical `generated_at` timestamp from PostgreSQL cache without consuming rate-limit quota.
5. **Force Regenerate the Executive Report (`?force=true`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     "http://localhost:8000/api/v1/audits/<SAMPLE_JOB_ID>/executive-report?force=true"
   ```
   - **Expected Outcome**: `200 OK` with an updated `generated_at` timestamp (or `429 Too Many Requests` with `AUDIT_REPORT_RATE_LIMITED` and `Retry-After` header after 10 uncached/forced generations per hour per IP).

---

### Scenario 2: Highlighted Multi-Sheet Excel Export & Formula Neutralization (User Story 2 - P2)

1. **Download the Highlighted Excel Workbook (`GET /api/v1/audits/{job_id}/export`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     "http://localhost:8000/api/v1/audits/<SAMPLE_JOB_ID>/export" `
     --output Q3_2026_Accounts_Payable_Ledger_audit_report.xlsx
   ```
   - **Expected Outcome (`ENV=local`)**: `200 OK` with `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` and `Content-Disposition: attachment; filename="Q3_2026_Accounts_Payable_Ledger_audit_report.xlsx"`.
2. **Inspect the Exported `.xlsx` Workbook**:
   - Open `Q3_2026_Accounts_Payable_Ledger_audit_report.xlsx` in Excel or via `openpyxl.load_workbook(...)`:
     - **Sheet 1 (`Executive KPI Dashboard`)**: Displays job KPIs, `Severity Breakdown`, `Anomalies by Class`, `Benford's Law Analysis`, and `Executive Summary`.
     - **Sheet 2 (`Highlighted Audited Data`)**: Contains all 362 data rows with conditional fill colors (`CRITICAL` crimson `#FEE2E2`, `HIGH` orange `#FFEDD5`, `MEDIUM` yellow `#FEF9C3`, `LOW` blue `#E0F2FE`), borders, and embedded cell comments on anomalous cells, plus a Benford violation comment on the `amount_usd` header cell.
     - **Formula Neutralization Check**: Row 123 (`row_index = 122`), column `memo`, which contained `=HYPERLINK("http://vendor-payments.example/update","Update bank details")`, is stored strictly as a string cell (`data_type == "s"`) prefixed with a single quote (`'=HYPERLINK(...)`) so Excel never executes the formula.
     - **Sheet 3 (`Anomaly Findings Log`)**: Contains the ranked table of persisted anomalies with frozen header row and auto-filter.

---

### Scenario 3: Strict Multitenancy, `409` Incomplete Guard & OIDC Task Verification (User Story 3 - P3)

1. **Verify Cross-Tenant Isolation (`404 AUDIT_JOB_NOT_FOUND`)**:
   - Register and log in as a standard user (`analyst@quantis.io`), then request `/executive-report` or `/export` for `<SAMPLE_JOB_ID>` (or another user's `job_id`).
   - **Expected Outcome**: `404 Not Found` with `{"detail": "Audit job not found.", "error_code": "AUDIT_JOB_NOT_FOUND"}`.
2. **Verify OIDC Protection on Internal Cloud Tasks Worker Endpoint (`POST /api/v1/internal/tasks/audit-jobs/{job_id}`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/internal/tasks/audit-jobs/<SAMPLE_JOB_ID>
   ```
   - **Expected Outcome**: `401 Unauthorized` with `{"detail": "...", "error_code": "AUTH_TOKEN_INVALID"}` when called without a valid GCP Service Account OIDC Bearer token.
