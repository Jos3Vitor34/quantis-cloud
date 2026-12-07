<div align="center">

# Quantis Cloud

[English](README.md) · [Português (BR)](README.pt-BR.md)

**Deterministic financial anomaly detection with guarded generative reporting, on scale-to-zero Google Cloud.**

[![CI](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml)
[![CD](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml)

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![SQLAlchemy 2.0](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?logo=sqlalchemy&logoColor=white)
![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![TypeScript strict](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![Tailwind CSS v4](https://img.shields.io/badge/Tailwind_CSS-v4-06B6D4?logo=tailwindcss&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Cloud Run](https://img.shields.io/badge/Cloud_Run-scale--to--zero-4285F4?logo=googlecloud&logoColor=white)
![Vertex AI](https://img.shields.io/badge/Vertex_AI-Gemini-8E75B2?logo=googlegemini&logoColor=white)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

[Live demo](#live-demo) ·
[Overview](#overview) ·
[Interface](#financial-ledger-interface) ·
[Architecture](#system-architecture--audit-pipeline) ·
[Highlights](#key-engineering-highlights) ·
[Local development](#local-development--quality-gates) ·
[API](#api-surface) ·
[License](#license)

</div>

---

## Live demo

> **Cloud Run URL:** https://quantis-web-1025217367368.us-central1.run.app/
>
> Click **Start the 1-click recruiter demo**. No account is needed; the demo session expires after one hour and opens two preloaded spreadsheet audits and two transaction batches.

## Overview

Quantis Cloud audits financial spreadsheets (CSV / XLSX ledgers) and transaction batches for
the anomalies an auditor looks for first: duplicates, statistical outliers, Benford's Law
deviations, payments split under approval limits, and spreadsheet formula injection.

The system is built on one rule: **every number is computed, never generated.**

| Layer | Responsibility | Can it change a figure? |
| :--- | :--- | :--- |
| **Deterministic engine** (Python) | Parses and validates the file, runs Benford's Law (χ²), Tukey IQR fences, Modified Z-scores, exact and key-based duplicate detection, missing-value and formula-injection checks; for batches, outlier, duplicate, round-number, threshold-splitting and suspicious-description rules. Computes counts, severities, financial exposure and the 0–100 batch risk score. | **Yes.** It is the only source of truth. |
| **Generative enrichment** (Vertex AI Gemini) | Writes the executive narrative, risk patterns, remediation plan and per-finding explanations from the engine's output. Optional (`VERTEX_AI_ENABLED`), default model `gemini-4-hydrogen` (`thinking_level=LOW`), JSON-schema constrained. Gemini 4 fixes its sampling temperature at 1.0, so determinism comes from the Python reconciliation and the numeral guard, not from the model. | **No.** Its counts are overwritten, and its prose is rejected unless every numeral passes the Numeric Consistency Guard. |

If Vertex AI is disabled, times out, returns malformed output, or states a figure the engine
did not compute, the API returns the **deterministic fallback** report instead. A report is
never blocked on the model, and the UI always says which engine wrote it.

## Financial Ledger Interface

| Sign-in and sample ledger | Spreadsheet audit workspace |
| :---: | :---: |
| [![Landing page with the 1-click demo and a sample ledger flagging entry 4413 as a possible duplicate](docs/screenshots/01-login-ledger.png)](docs/screenshots/01-login-ledger.png) | [![Spreadsheet audits master-detail view of the Q3 accounts-payable sample: severity chips and a double-ruled financial exposure of $283,900.00](docs/screenshots/02-spreadsheet-audit.png)](docs/screenshots/02-spreadsheet-audit.png) |
| **Transaction batch workspace** | **Benford's Law analysis** |
| [![Transaction batches view of the Q4 wire disbursements sample: a 92.55 critical risk score on a banded 0–100 scale, $202,556.80 exposure and flagged transactions](docs/screenshots/03-transaction-batches.png)](docs/screenshots/03-transaction-batches.png) | [![Benford's Law first-digit test on amount_usd in the Q3 sample: chi-square 329.93 against a 15.51 limit, with a spike at leading digit 4 from invoices split under a $5,000 approval limit](docs/screenshots/04-benford-analysis.png)](docs/screenshots/04-benford-analysis.png) |

The UI is designed as an **audit ledger**, not a dark SaaS console (the full spec is
[`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)):

- **Self-hosted variable typography**, with no third-party font requests:
  **Source Serif 4** for headings and carried totals (lining, tabular figures),
  **Source Sans 3** for UI and body text, and **Source Code Pro** for identifiers and
  neutralized formula payloads only.
- **The carried total**: one serif figure over a double rule per view (the financial
  exposure, the batch risk score), with the cents set smaller, as in a paper ledger.
- **Master-detail workspaces**: spreadsheet audits and transaction batches each have a
  280px rail (list and intake form) beside the selected item's detail; below 1024px they
  stack, with no horizontal scroll at 390px.
- **Three badge grammars** that never share a style: lifecycle (glyph + word), judgement
  (severity and risk-tier chips with a rank glyph), and provenance (Sample, Rules engine,
  AI-enriched). Colour never carries meaning alone.
- **Zero-clutter rules enforced in CI**: [`frontend/tests/designSystem.test.ts`](frontend/tests/designSystem.test.ts)
  pins every colour token and type step, checks the self-hosted faces come first, and fails
  the build if any source file uses a shadow, gradient, blur or backdrop utility.

## System Architecture & Audit Pipeline

### Production topology (GCP, `us-central1`)

```mermaid
flowchart LR
    user(["Browser"])

    subgraph gh["GitHub Actions"]
        ci["CI<br/>gitleaks · ruff · mypy · pytest<br/>eslint · tsc · vitest · build"]
        cd["CD<br/>build → migrate → candidate<br/>→ smoke check → traffic"]
    end

    subgraph gcp["Google Cloud"]
        wif["Workload Identity<br/>Federation"]
        ar["Artifact Registry"]
        web["Cloud Run<br/>quantis-web<br/>nginx + React SPA"]
        api["Cloud Run<br/>quantis-api<br/>FastAPI · 0–2 instances"]
        tasks["Cloud Tasks"]
        gcs[("Cloud Storage<br/>uploads · exports")]
        sm["Secret Manager"]
        vertex["Vertex AI<br/>Gemini"]
    end

    neon[("Neon<br/>PostgreSQL 16")]

    user -->|HTTPS| web
    user -->|"JSON API · Bearer JWT"| api
    user -.->|"V4 signed URL download"| gcs
    api -->|"asyncpg"| neon
    api -->|"save / read / sign"| gcs
    api -->|"enqueue audit / batch job"| tasks
    tasks -->|"OIDC-authenticated callback"| api
    api -->|"structured JSON synthesis"| vertex
    sm -->|secrets| api
    cd -->|"OIDC token, no keys"| wif
    wif --> ar
    cd -->|"alembic upgrade head"| neon
    sm -->|"migration URL"| cd
    ar --> web
    ar --> api
```

Both services scale to zero (`min-instances=0`, `max-instances=2`). No Cloud SQL, Redis,
load balancer or Cloud Armor: the platform is designed to run for under $10 a month.
Locally (`ENV=local`), Cloud Storage becomes a local upload directory and Cloud Tasks becomes
FastAPI background tasks, behind the same interfaces.

### The four-stage audit pipeline

```mermaid
flowchart TD
    A["<b>1 · Ingestion and validation</b><br/>size caps per tier · magic bytes · XLSX zip-bomb guard<br/>header sanitization · CSV delimiter sniffing<br/>formula triggers = + - @ detected and neutralized"]
    B["<b>2 · Deterministic engine</b><br/>Benford's Law χ² · Tukey IQR · Modified Z-score<br/>exact and key-based duplicates · missing values · formula injection<br/>batches: outliers · duplicates · round numbers · threshold splitting<br/>→ findings, severities, exposure, risk score"]
    C{"Vertex AI<br/>enabled?"}
    D["<b>3 · Vertex AI enrichment</b><br/>gemini-4-hydrogen · response schema<br/>sees the top findings only, formula payloads withheld"]
    E{"<b>4 · Numeric Consistency Guard</b><br/>counts and severities reconciled<br/>every numeral in the prose<br/>matches computed ground truth?"}
    F["AI-enriched report<br/>narrative by the model,<br/>figures by the engine"]
    G["Deterministic fallback report<br/>written by the rules engine"]
    H[("PostgreSQL<br/>findings · report · evaluation")]

    A --> B --> C
    C -->|yes| D --> E
    C -->|"no, or clean batch"| G
    D -.->|"timeout · error · invalid JSON"| G
    E -->|pass| F
    E -->|"unverified figure"| G
    F --> H
    G --> H
```

## Key Engineering Highlights

- **Numeric Consistency Guard.** Before any model text is stored, the service reads every
  numeral in the narrative, the per-finding explanations and the model's audit flags, and
  checks each one, at the precision it was written, against an allow-list built only from
  deterministic results: totals, counts and shares by severity and category, amount
  statistics, rule constants, and the flagged rows' own values. One unverified figure sends the
  whole report to the deterministic fallback. The model can raise a batch's risk tier but never
  lower it, and its own scores are excluded from the allow-list, so it cannot self-authorize a
  number.
- **CSV / Excel formula injection neutralization.** Cells starting with `=`, `+`, `-` or `@` are
  flagged as CRITICAL findings and stored with a leading `'`, while signed amounts such as
  `-$1,200.00` and zero-balance `-` placeholders are exempt. XLSX formulas are read both as
  text and as cached values, so dangerous ones (DDE, `HYPERLINK`, `WEBSERVICE`, command
  vectors) are caught and benign ones keep their computed value. The highlighted Excel export
  never writes a live formula cell, and formula payloads are withheld from the LLM prompt.
- **Keyless deployment with GitHub OIDC and Workload Identity Federation.** No service-account
  key or GitHub secret is used. CD builds both images, runs migrations from a Secret Manager URL
  (refusing Neon's pooled endpoint), deploys tagged candidate revisions with no traffic,
  smoke-checks `/api/v1/health`, and only then shifts traffic. A failed step leaves the previous
  revision live.
- **Secure sessions.** Argon2id password hashing, 15-minute HS256 access JWTs, and opaque
  384-bit refresh tokens stored as SHA-256 digests and rotated single-use under a row lock.
  Demo sessions are capped at one hour; tenant isolation returns 404 on every cross-tenant read.
- **Contract-first API.** [`specs/openapi.yaml`](specs/openapi.yaml) is canonical: contract tests
  validate live responses against it and require the generated `/openapi.json` to match it
  structurally (18 operations, one `ErrorResponse` envelope with 17 error codes).
- **Test suite (verified on 2026-11-17):**
  - **Backend: 2,196 tests pass** (1 POSIX-only skip) across 38 modules (22 unit, 4 contract,
    12 integration) against a real PostgreSQL 16, plus `ruff`, `ruff format` and strict `mypy`
    (88 source files).
  - **Frontend: 348 tests pass** across 17 Vitest files, plus `eslint` (strict type-checked, zero
    warnings) and `tsc --noEmit` in strict mode.

### Tech stack

| Layer | Technology |
| :--- | :--- |
| Backend ([`backend/`](backend)) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async, asyncpg), Alembic, Pydantic v2, PyJWT, `pwdlib[argon2]`, pandas, NumPy, openpyxl, `google-genai`, Google Cloud Storage and Cloud Tasks clients |
| Frontend ([`frontend/`](frontend)) | React 18, TypeScript (strict), Vite, Tailwind CSS v4, React Router, Vitest + React Testing Library |
| Data | PostgreSQL 16 (Docker Compose locally, Neon in production), migrations in [`backend/alembic/versions/`](backend/alembic/versions) |
| Cloud | Cloud Run, Cloud Tasks, Cloud Storage, Secret Manager, Artifact Registry, Vertex AI (default model `gemini-4-hydrogen` in `global`, set by `VERTEX_MODEL_NAME`) |
| Delivery | GitHub Actions ([`ci.yml`](.github/workflows/ci.yml), [`cd.yml`](.github/workflows/cd.yml)), Workload Identity Federation, pre-commit (`gitleaks`, `ruff`) |
| Dependencies | [`backend/pyproject.toml`](backend/pyproject.toml) + [`backend/uv.lock`](backend/uv.lock); [`frontend/package.json`](frontend/package.json) + [`frontend/package-lock.json`](frontend/package-lock.json) |

## Local Development & Quality Gates

**Prerequisites:** Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js ≥ 22.12, and Docker.

### 1. Database and configuration

```bash
# From the repository root
docker compose up -d postgres          # PostgreSQL 16 on 127.0.0.1:5432
cp .env.example .env                   # PowerShell: Copy-Item .env.example .env
```

Set `JWT_SECRET_KEY` in `.env` to a random value, for example the output of
`python -c "import secrets; print(secrets.token_urlsafe(64))"`. `.env` is git-ignored and
read from the repository root. Use `127.0.0.1` rather than `localhost` for the database: on
Windows, `localhost` tries IPv6 first and adds about 2 s to every new connection.

### 2. Backend API

```bash
cd backend
uv sync --frozen --extra dev           # creates backend/.venv from uv.lock
uv run alembic upgrade head            # applies backend/alembic/versions/0001–0004
uv run uvicorn app.main:app --reload --port 8000
```

Health check: `curl http://127.0.0.1:8000/api/v1/health`. Interactive API docs are served at
`http://127.0.0.1:8000/docs`.

### 3. Frontend

```bash
cd frontend
npm ci
npm run dev                            # http://localhost:5173
```

Open the app at `http://localhost:5173` (the default `CORS_ORIGINS` allows that origin only).
With `VERTEX_AI_ENABLED=false` (the default), every report uses the deterministic engine, and
no Google Cloud credentials are needed.

### 4. Quality gates

These are the commands CI runs on every push and pull request.

```bash
# Backend (from backend/; DB-backed tests need the Postgres container running)
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests
uv run pytest --cov=app --cov-report=term-missing

# Frontend (from frontend/)
npm run lint
npx tsc --noEmit
npx vitest run
npm run build

# End-to-end (from frontend/; needs the API on 127.0.0.1:8000 and the web image on localhost:5173)
npm run test:e2e
```

The test harness creates and drops its own `quantis_test` database on each run, so do not run
two `pytest` processes at the same time. Install the git hooks once per clone with
`uvx pre-commit install`.

## API Surface

All routes are under `/api/v1`. Errors always use one envelope:
`{"detail": "...", "error_code": "..."}`.

| Area | Endpoints |
| :--- | :--- |
| System | `GET /health` |
| Auth | `POST /auth/register` · `POST /auth/login` · `POST /auth/demo` · `POST /auth/refresh` · `POST /auth/logout` · `GET /auth/me` |
| Spreadsheet audits | `POST /audits` · `GET /audits` · `GET /audits/{job_id}` · `GET /audits/{job_id}/report` · `GET /audits/{job_id}/executive-report` · `GET /audits/{job_id}/export` |
| Transaction batches | `POST /batches` · `GET /batches` · `GET /batches/{batch_id}` |
| Workers (Cloud Tasks, OIDC only) | `POST /internal/tasks/audit-jobs/{job_id}` · `POST /internal/tasks/batch-evaluations/{batch_id}` |

## Repository Layout

```text
.github/workflows/   ci.yml, cd.yml
backend/             FastAPI app (app/), Alembic migrations, tests/{unit,contract,integration}, Dockerfile
frontend/            React SPA (src/), Vitest suites (tests/), Dockerfile + nginx.conf
specs/               openapi.yaml (canonical contract), domain.md, one folder per feature (001–004)
sample_data/         demo_ledger_anomalies.csv, a reference ledger with known findings
docs/screenshots/    README screenshots
FRONTEND_DESIGN.md   the ledger design system
```

Development is spec-driven and test-first: each feature in `specs/` has a spec, plan, data
model, contract and task list, and tasks are delivered red-green-refactor with conventional
commits that reference their task IDs.

## License

Licensed under the [Apache License 2.0](./LICENSE). See [NOTICE](./NOTICE) for attribution.
