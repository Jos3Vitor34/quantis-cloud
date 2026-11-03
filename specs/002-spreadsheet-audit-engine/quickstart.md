# Quickstart & Validation Guide: Spreadsheet Ingestion & Statistical Auditing Engine

**Feature**: `002-spreadsheet-audit-engine`  
**Canonical Contracts**: [data-model.md](./data-model.md) | [contracts/openapi.yaml](./contracts/openapi.yaml) | [specs/domain.md](../../specs/domain.md) | [specs/openapi.yaml](../../specs/openapi.yaml)

---

## 1. Prerequisites

- **Python**: `3.12+` (with `pandas`, `numpy`, `openpyxl`, and `python-multipart` installed in the project virtual environment)
- **Node.js**: `20+` (for frontend TypeScript type-checking and workspace UI tests)
- **Docker & Docker Compose**: Required for local PostgreSQL 16 instance
- **Environment Configuration**: Verify `.env` in the repository root includes the local ingestion defaults (matching `.env.example` and `docker-compose.yml`):
  - `ENV=local`
  - `DATABASE_URL=postgresql+asyncpg://quantis:quantis@localhost:5432/quantis`
  - `JWT_SECRET_KEY=<at-least-32-byte-random-secret>`
  - `LOCAL_UPLOAD_DIR=/tmp/uploads` (or default OS temporary directory on Windows)
  - `MAX_UPLOAD_BYTES_STANDARD=26214400` (25 MB)
  - `MAX_UPLOAD_BYTES_DEMO=5242880` (5 MB)
  - `MAX_ROWS_STANDARD=100000`
  - `MAX_ROWS_DEMO=25000`
  - `MAX_COLUMNS_STANDARD=100`
  - `MAX_COLUMNS_DEMO=50`
  - `MAX_XLSX_UNCOMPRESSED_BYTES=262144000` (250 MiB)
  - `MAX_PERSISTED_ANOMALIES_PER_JOB=1000`
  - `AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR=20`
  - `AUDIT_WORKER_CONCURRENCY=1`

---

## 2. Local Setup & Test Execution Commands

### 2.1 Start Local Database & Run Migrations

```powershell
# Start local PostgreSQL container
docker compose up -d postgres

# Apply Alembic migrations (including 0002_create_audit_jobs_and_anomalies)
cd backend
alembic upgrade head
```

### 2.2 Run Automated TDD Test Suite & Static Analysis Gates

```powershell
# Run contract, unit, and integration tests for Feature 001 & Feature 002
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

### Scenario 1: Tiered Spreadsheet Ingestion & Magic-Byte Validation (User Story 1 - P1)

1. **Provision a Demo Session (`POST /api/v1/auth/demo`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/demo
   ```
   - Save the returned `access_token` as `<DEMO_TOKEN>`.
2. **Upload a Valid Financial Dataset (`POST /api/v1/audits`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/audits `
     -H "Authorization: Bearer <DEMO_TOKEN>" `
     -F "file=@sample_data/demo_ledger_anomalies.csv" `
     -F "key_columns=invoice_id,vendor_code"
   ```
   - **Expected Outcome**: `202 Accepted` within `< 2 seconds` returning an `AuditJobResponse` JSON payload (`status: "PENDING"` or `"PROCESSING"`, `file_format: "CSV"`, `is_sample: false`).
3. **Verify Magic-Byte Spoofing Rejection**:
   - Rename a binary file (e.g., an executable starting with `MZ` or a random binary with NUL bytes) to `spoofed.csv` and upload to `POST /api/v1/audits`.
   - **Expected Outcome**: `422 Unprocessable Content` with `{"detail": "...", "error_code": "AUDIT_FILE_INVALID"}`.
4. **Verify Tiered File Size Limit (`5 MB` Demo vs `25 MB` Standard)**:
   - Upload a `6 MB` valid CSV using `<DEMO_TOKEN>`.
   - **Expected Outcome**: `413 Content Too Large` with `{"detail": "...", "error_code": "AUDIT_FILE_TOO_LARGE"}`.

---

### Scenario 2: Deterministic Statistical Auditing Engine (User Story 2 - P2)

1. **Poll Until Completion (`GET /api/v1/audits/{job_id}`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     http://localhost:8000/api/v1/audits/<JOB_ID>
   ```
   - **Expected Outcome**: `200 OK` within `< 200ms` transitioning to `status: "COMPLETED"`, populated `row_count`, `column_count`, `anomaly_count > 0`, and `completed_at`.
2. **Inspect Statistical Report (`GET /api/v1/audits/{job_id}/report`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     "http://localhost:8000/api/v1/audits/<JOB_ID>/report?limit=50&offset=0"
   ```
   - **Expected Outcome**: `200 OK` returning `AuditReportResponse` containing:
     - `metadata_summary.columns`: Inferred types, missing counts, IQR, and MAD per column.
     - `metadata_summary.benford_analyses`: Observed vs. expected digit `1`–`9` frequencies, exact $\chi^2$ statistic, $p$-value, and `status` (`"CONFORMS"`, `"VIOLATION"`, or `"INSUFFICIENT_SAMPLE_SIZE"`).
     - `anomalies`: Deterministic findings for `BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, and `MISSING_VALUE`, with any formula-prefixed cell values neutralized via leading `'`.

---

### Scenario 3: Preloaded Demo Samples & Tenant Isolation (User Story 3 - P3)

1. **List Audits as a Demo Evaluator (`GET /api/v1/audits`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_TOKEN>" `
     http://localhost:8000/api/v1/audits
   ```
   - **Expected Outcome**: `200 OK` returning `AuditJobListResponse` containing both the demo user's uploaded job (`is_sample: false`) and the preloaded read-only sample audit jobs (`is_sample: true`).
2. **Verify Cross-Tenant Access Rejection (`404 Not Found`)**:
   - Register and log in as a standard user (`analyst@quantis.io`), then request `<JOB_ID>` created by `<DEMO_TOKEN>` (or a preloaded `is_sample: true` job ID).
   - **Expected Outcome**: `404 Not Found` with `{"detail": "Audit job not found.", "error_code": "AUDIT_JOB_NOT_FOUND"}`.
