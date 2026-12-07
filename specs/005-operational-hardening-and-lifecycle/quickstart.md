# Quickstart & Verification Scenarios: Feature 005

## 1. Local Verification Commands

### Backend (`backend/`)
```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -v
..\.venv\Scripts\python.exe -m ruff check .
..\.venv\Scripts\python.exe -m ruff format --check .
..\.venv\Scripts\python.exe -m mypy app tests
```

### Frontend (`frontend/`)
```powershell
cd frontend
npm run lint
npx tsc --noEmit
npx vitest run
```

## 2. Production Cloud Scheduler Provisioning (GCP Free Tier — $0/month)

Run once after deploying Feature 005 to `quantis-api` (uses the existing Cloud Tasks OIDC service account and audience):

```powershell
gcloud scheduler jobs create http quantis-maintenance-sweep `
  --location=us-central1 `
  --schedule="0 * * * *" `
  --uri="https://<QUANTIS_API_URL>/api/v1/internal/maintenance/sweep" `
  --http-method=POST `
  --oidc-service-account-email="<CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL>" `
  --oidc-token-audience="<CLOUD_TASKS_OIDC_AUDIENCE>" `
  --attempt-deadline=60s
```

Verify manual trigger:
```powershell
gcloud scheduler jobs run quantis-maintenance-sweep --location=us-central1
```

## 3. End-to-End Verification Scenarios

1. **Maintenance Sweep OIDC Guard**:
   - `POST http://127.0.0.1:8000/api/v1/internal/maintenance/sweep` without token -> `401 AUTH_TOKEN_INVALID`.
   - With valid OIDC token (verified in integration tests) -> `200 OK` with `MaintenanceSweepResponse` counts; second consecutive call returns all `0` counts.
2. **Production Export JSON Signed URL**:
   - In `ENV=local`: `GET /api/v1/audits/{job_id}/export` returns `200 OK` with `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`.
   - With `SigningStorage` / `GCSStorageProvider`: `GET /api/v1/audits/{job_id}/export` returns `200 OK` with `application/json` (`{download_url, expires_at, filename}`); frontend downloads directly via anchor navigation without a second `fetch()`.
3. **Batch Panel Background Default**:
   - Open `BatchAnomalyPanel` in the workspace -> "Evaluate in the background" is checked by default (`sync=false`).
4. **Linux CI Gates**:
   - `test_real_create_task_request_protobuf_for_audit_and_batch` passes on GitHub Actions Linux runner (skips cleanly on Windows if `cygrpc` is blocked).
   - `test_migration_safety.py` passes on `alembic upgrade 0004_tx_batch_evaluations:head --sql`.
