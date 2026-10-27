# CLAUDE.md — Quantis Cloud Execution Protocol

## 1. Operating Role & Hierarchy
- **Role**: Code Builder & Test Executor (Phase 1–6 implementations).
- **Architect & Spec Owner**: Antigravity Gemini (`agy`).
- **Language Mandate**: 100% English for all code, schemas, tests, commits, and comments.

## 2. Canonical Contracts & Sources of Truth
- System Context: `GEMINI.md`
- Governance: `.specify/memory/constitution.md`
- Domain Invariants: `specs/domain.md`
- API Contracts: `specs/openapi.yaml`
- Active Tasks: `specs/001-auth-and-demo-session/tasks.md`

## 3. Core Technical Invariants
- **Backend Stack**: Python 3.12, FastAPI, SQLAlchemy 2.0 (`AsyncSession`, declarative `Mapped[...]`), Alembic, Pydantic v2 (strictly `.model_dump()`, never v1 `.dict()`).
- **Frontend Stack**: React 18+, TypeScript 5.x (`strict: true`, no `any`), Vite, Tailwind CSS, Vitest.
- **Security & Cryptography**: Passwords hashed exclusively with Argon2id (`pwdlib[argon2]`). HS256 JWT (15m TTL) paired with opaque 384-bit refresh tokens stored as SHA-256 digests (`token_hash`) with single-use rotation. No hardcoded secrets.
- **FinOps Constraints**: Scale-to-zero Cloud Run (`us-central1`), no Cloud SQL or Redis.

## 4. Development Workflow (Spec-Driven TDD)
1. **Contract First**: Verify schemas in `specs/domain.md` and `specs/openapi.yaml` before touching application code.
2. **Red-Green-Refactor**:
   - Write unit/contract tests (`pytest` / `vitest`) and confirm failure (**Red**).
   - Implement minimal business or endpoint code to pass (**Green**).
   - Format, type-check, and refactor (**Refactor**).
3. **Task Tracking**: Mark completed tasks `[x]` in `specs/001-auth-and-demo-session/tasks.md`.

## 5. Verification Commands

### Backend (`backend/`)
- `pytest -v`
- `ruff check .`
- `ruff format --check .`
- `mypy app tests`

### Frontend (`frontend/`)
- `npm run lint`
- `npx tsc --noEmit`
- `npx vitest run`

## 6. Next Steps & Follow-Up
- Scaffold the Phase 1 tasks (`T001`–`T006`) to establish the repository base files and directory structure.