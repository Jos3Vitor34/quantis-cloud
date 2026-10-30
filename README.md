# Quantis Cloud

Quantis Cloud is a scale-to-zero audit platform. This repository currently ships feature
`001-auth-and-demo-session`: standard accounts, a 1-click recruiter demo session, and
single-use refresh-token rotation.

| Layer | Stack |
| :--- | :--- |
| Backend (`backend/`) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async, asyncpg), Alembic, Pydantic v2, PyJWT, Argon2id (`pwdlib`) |
| Frontend (`frontend/`) | React 18, TypeScript (strict), Vite, Tailwind CSS v4, React Router, Vitest |
| Database | PostgreSQL 16 (Docker Compose locally, Neon in production) |

Specs live in `specs/` (`openapi.yaml` is the canonical API contract). Governance is in
`.specify/memory/constitution.md`.

## Setup

Prerequisites: Python 3.12, Node.js 20+, Docker (for PostgreSQL).

```powershell
# 1. Database
docker compose up -d postgres

# 2. Backend (from the repository root)
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e "backend[dev]"
Copy-Item .env.example .env      # then set JWT_SECRET_KEY to a random value
cd backend
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 3. Frontend (another terminal)
cd frontend
npm install
npm run dev                      # http://localhost:5173
```

`.env` is git-ignored. Production secrets come from Secret Manager, never from files. Install the
git hooks once per clone with `uvx pre-commit install` (gitleaks + ruff).

## Tests and quality gates

```powershell
# Backend (from backend/; needs `docker compose up -d postgres` for DB-backed tests)
pytest -v
ruff check .
ruff format --check .
mypy app tests

# Frontend (from frontend/)
npm run lint
npx tsc --noEmit
npx vitest run
```

End-to-end scenarios are in `specs/001-auth-and-demo-session/quickstart.md`.

## API summary

All endpoints are under `/api/v1/auth`. Tokens travel in JSON bodies and the `Authorization`
header, never in cookies. Every error body is `{"detail": "...", "error_code": "..."}`.

| Endpoint | Purpose | Success |
| :--- | :--- | :--- |
| `POST /demo` | Create a temporary demo user (10/hour/IP) | `200` `TokenResponse` |
| `POST /register` | Create a standard account (10/hour/IP) | `201` `UserResponse` (no tokens) |
| `POST /login` | Exchange email and password for tokens (10/minute/IP) | `200` `TokenResponse` |
| `POST /refresh` | Rotate a single-use refresh token | `200` `TokenResponse` |
| `POST /logout` | Revoke a refresh token (idempotent) | `200` `MessageResponse` |
| `GET /me` | Current user profile (Bearer access token) | `200` `UserResponse` |

### Session flow

1. The client obtains a `TokenResponse` from `/demo` or `/login`: a 15-minute HS256 access JWT and
   an opaque refresh token. Only the SHA-256 digest of the refresh token is stored.
2. The SPA keeps tokens in memory only. On a `401` it renews once through `/refresh` and retries
   the call once; simultaneous `401`s share one renewal.
3. `/refresh` locks the token row (`SELECT ... FOR UPDATE`), revokes it and inserts its successor
   in one transaction. Presenting a spent token again returns `401 AUTH_TOKEN_REVOKED`.
4. `/logout` revokes the refresh token; the SPA always clears its local state, even if the call
   fails.
5. Demo users expire one hour after creation, regardless of refresh. Their refresh tokens and
   access tokens are capped at that deadline.

### Security notes

- Passwords: Argon2id, concurrency-limited; login failures never reveal whether an account exists.
- Request bodies reject unknown fields (`additionalProperties: false`).
- CORS allows only the configured origins and the `GET`/`POST` methods, without credentials.
- Rate limits are per instance (in memory); with `max-instances=2` the effective burst can double.
