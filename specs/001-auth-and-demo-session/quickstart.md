# Quickstart & Validation Guide: Authentication, Users & Recruiter Demo Login

**Feature**: `001-auth-and-demo-session`  
**Canonical Contracts**: [data-model.md](./data-model.md) | [contracts/openapi.yaml](./contracts/openapi.yaml) | [specs/domain.md](../../specs/domain.md) | [specs/openapi.yaml](../../specs/openapi.yaml)

---

## 1. Prerequisites

- **Python**: `3.12+`
- **Node.js**: `20+` (for frontend TypeScript type-checking and login/demo UI tests)
- **Docker & Docker Compose**: Required for local PostgreSQL 16 instance (or full stack execution)
- **Environment Configuration**: Copy `.env.example` to `.env` in the repository root and verify local defaults:
  - `ENV=local`
  - `DATABASE_URL=postgresql+asyncpg://quantis:quantis_local@localhost:5432/quantis_db`
  - `JWT_SECRET_KEY=<at-least-32-byte-random-secret>`
  - `ACCESS_TOKEN_EXPIRE_MINUTES=15`
  - `REFRESH_TOKEN_EXPIRE_DAYS=7`
  - `DEMO_SESSION_TTL_MINUTES=60`
  - `DEMO_RATE_LIMIT_PER_HOUR=10`

---

## 2. Local Setup & Test Execution Commands

### 2.1 Start Local Database & Run Migrations

```powershell
# Start local PostgreSQL container
docker compose up -d postgres

# Activate backend virtual environment and apply Alembic migrations
cd backend
alembic upgrade head
```

### 2.2 Run Automated TDD Test Suite & Static Analysis Gates

```powershell
# Run contract and unit tests for Feature 001
cd backend
pytest tests/contract/test_auth_openapi.py tests/unit/test_auth_service.py tests/integration/test_auth_endpoints.py -v

# Run mandatory Python code quality gates (Constitution Principle I)
ruff check .
ruff format --check .
mypy app tests
```

```powershell
# Run mandatory Frontend type-check and lint gates (Constitution Principle I)
cd ../frontend
npm run lint
npx tsc --noEmit
```

---

## 3. End-to-End Validation Scenarios

Start the API server locally (`uvicorn app.main:app --reload --port 8000` inside `backend/`) and validate the 3 user stories against the [OpenAPI 3.1 Contract](./contracts/openapi.yaml).

### Scenario 1: 1-Click Recruiter Demo Login & Rate Limiting (User Story 1 - P1)

1. **Provision Demo Session**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/demo
   ```
   - **Expected Outcome**: `200 OK` within `< 3 seconds` returning a `TokenResponse` JSON payload with `access_token`, `refresh_token`, `token_type: "bearer"`, and `user.is_demo: true`.
2. **Inspect Demo Profile (`GET /api/v1/auth/me`)**:
   ```powershell
   curl -i -H "Authorization: Bearer <DEMO_ACCESS_TOKEN>" http://localhost:8000/api/v1/auth/me
   ```
   - **Expected Outcome**: `200 OK` with `is_demo: true` and normalized `demo-<uuid>@demo.quantis.local` email; `hashed_password` is never present.
3. **Verify Rate Limiting (`10 requests / hour / IP`)**:
   - Execute `POST /api/v1/auth/demo` 10 times from the same IP address (all return `200 OK`), then execute the 11th request.
   - **Expected Outcome**: The 11th request returns `429 Too Many Requests` with a `Retry-After` header and `{"detail": "...", "error_code": "AUTH_DEMO_RATE_LIMITED"}`.

---

### Scenario 2: Standard User Registration & Login (User Story 2 - P2)

1. **Register New Analyst Account (`POST /api/v1/auth/register`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/register `
     -H "Content-Type: application/json" `
     -d '{"email": "  Analyst@Quantis.io ", "password": "StrongAuditPass2026!"}'
   ```
   - **Expected Outcome**: `201 Created` returning `UserResponse` with normalized email `"analyst@quantis.io"` and `is_demo: false` (no tokens issued on registration).
2. **Verify Duplicate Email Rejection**:
   - Repeat the same registration request with `"analyst@quantis.io"`.
   - **Expected Outcome**: `409 Conflict` with `error_code: "AUTH_EMAIL_ALREADY_EXISTS"`.
3. **Authenticate via Standard Login (`POST /api/v1/auth/login`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/login `
     -H "Content-Type: application/json" `
     -d '{"email": "analyst@quantis.io", "password": "StrongAuditPass2026!"}'
   ```
   - **Expected Outcome**: `200 OK` returning `TokenResponse` (`access_token`, `refresh_token`, `expires_in: 900`, `user.is_demo: false`).

---

### Scenario 3: Single-Use Token Rotation & Logout (User Story 3 - P3)

1. **Rotate Credentials (`POST /api/v1/auth/refresh`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/refresh `
     -H "Content-Type: application/json" `
     -d '{"refresh_token": "<INITIAL_REFRESH_TOKEN>"}'
   ```
   - **Expected Outcome**: `200 OK` with a new `access_token` and a new `refresh_token`.
2. **Verify Replay Rejection on Old Refresh Token**:
   - Re-submit `<INITIAL_REFRESH_TOKEN>` to `POST /api/v1/auth/refresh`.
   - **Expected Outcome**: `401 Unauthorized` with `error_code: "AUTH_TOKEN_REVOKED"`.
3. **Explicit Logout (`POST /api/v1/auth/logout`)**:
   ```powershell
   curl -i -X POST http://localhost:8000/api/v1/auth/logout `
     -H "Content-Type: application/json" `
     -d '{"refresh_token": "<NEW_REFRESH_TOKEN>"}'
   ```
   - **Expected Outcome**: `200 OK` (`{"message": "Session terminated successfully."}`). Subsequent attempts to refresh using `<NEW_REFRESH_TOKEN>` return `401 Unauthorized`.
