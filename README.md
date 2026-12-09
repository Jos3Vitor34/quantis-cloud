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
[Layout](#repository-layout) ·
[License](#license)

</div>

---

## Live demo

> **Cloud Run URL:** https://quantis-web-1025217367368.us-central1.run.app/
>
> Click **Explore 1-click demo** for instant recruiter access. No sign-up is required; the demo session lasts one hour and opens two preloaded spreadsheet audits and two transaction batches.
>
> **Full EN / PT-BR localization & themes:** The interface follows the browser's language and can be switched anytime with the **EN / PT** control in the header (persisted locally), localizing both the UI and deterministic rules-engine output (audit flags, severities, categories, and rules narratives; free-form LLM prose stays in its generated language). Switch between **Light**, **Dark (Night Ledger)**, and **System** themes from the same header bar.
>
> **Scale-to-zero warm-up:** The API scales to zero when idle. Opening the page sends a lightweight `GET /api/v1/health` probe while you read, so clicking the demo usually lands on a warm instance; right after a long idle period the first click can still take a few seconds.

## Overview

Quantis Cloud audits financial spreadsheets (CSV / XLSX ledgers) and transaction batches for the anomalies an auditor looks for first: duplicates, statistical outliers, Benford's Law deviations, payments split under approval limits, and spreadsheet formula injection.

The system is built on one rule: **every number is computed, never generated.**

| Layer | Responsibility | Can it change a figure? |
| :--- | :--- | :--- |
| **Deterministic engine** (Python) | Parses and validates the file, runs Benford's Law (χ²) on eligible monetary columns, Tukey IQR fences, Modified Z-scores, exact and key-based duplicate detection, missing-value and formula-injection checks; for batches, applies outlier, duplicate, round-number, threshold-splitting, and suspicious-description rules. Computes counts, severities, financial exposure, and the 0–100 batch risk score. | **Yes.** It is the only source of truth. |
| **Generative enrichment** (Vertex AI Gemini) | Writes the executive narrative, risk patterns, remediation plan, and per-finding explanations from the engine's output. Optional (`VERTEX_AI_ENABLED`), default model `gemini-4-hydrogen` (`GCP_LOCATION=global`, `thinking_level=LOW`), JSON-schema constrained. Because Gemini 4 fixes sampling temperature at 1.0, determinism comes from Python reconciliation and the numeral guard rather than the model. | **No.** Its counts are overwritten, and its prose is rejected unless every numeral passes the Numeric Consistency Guard. |

If Vertex AI is disabled, times out, returns malformed output, or states a figure the engine did not compute, the API returns the **deterministic fallback** report instead. A report is never blocked on the model, and the UI always shows which engine wrote it.

## Financial Ledger Interface

Shown below in **Dark Mode (Night Ledger)** with the **EN** locale active (Light and System themes are one click away in the header):

| Landing page & sample ledger | Spreadsheet audits workspace |
| :---: | :---: |
| [![Landing page in Night Ledger dark mode with the balanced hero, 1-click demo CTA, sample ledger flagging entry 4413 as a possible duplicate, and three core pillars](docs/screenshots/01-landing-en.png)](docs/screenshots/01-landing-en.png) | [![Spreadsheet audits workspace showing Q3 accounts-payable KPIs, severity chips, executive summary with $283,900.00 carried total over a double rule, and sticky On this page outline](docs/screenshots/02-spreadsheet-audit-en.png)](docs/screenshots/02-spreadsheet-audit-en.png) |
| **Benford's Law internal tab & chart** | **Findings & columns internal tab** |
| [![Benford's Law tab on amount_usd in the Q3 sample: chi-square 329.93 against a 15.51 limit, highlighting the spike at leading digit 4 from invoices split under a $5,000 approval limit](docs/screenshots/03-benford-analysis-en.png)](docs/screenshots/03-benford-analysis-en.png) | [![Findings and columns tab showing type and severity filters, neutralized HYPERLINK formula injection payload in monospace, and tabular audit findings](docs/screenshots/04-findings-columns-en.png)](docs/screenshots/04-findings-columns-en.png) |

| Transaction batches workspace |
| :---: |
| [![Transaction batches workspace showing Q4 wire disbursements with a 92.55 critical risk score on a banded 0–100 scale, $202,556.80 exposure, and flagged transactions with human-readable audit flags](docs/screenshots/05-transaction-batches-en.png)](docs/screenshots/05-transaction-batches-en.png) |

The UI is designed as a **modern financial audit ledger** (full design spec in [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)):

- **Light, Dark ("Night Ledger") & System themes:** Semantic Tailwind CSS v4 tokens (`@theme`) switch cleanly across canvas (`ledger`), raised (`surface`), and inset (`sunken`) layers with 1px hairlines and restrained depth.
- **Self-hosted variable typography** (zero third-party font requests): **Plus Jakarta Sans** for display headings and carried totals (`lnum tnum`), **DM Sans** for UI and body text, and **Roboto Mono** strictly for identifiers and neutralized formula payloads.
- **The carried total:** One large tabular figure over a 3px double rule per view (financial exposure or batch risk score), with smaller cents like a paper ledger.
- **Tabbed workspaces, slide-over submission & sticky outline:** Top-level module tabs separate **Spreadsheet audits** and **Transaction batches**; internal report tabs organize **Risks & remediation**, **Benford's Law**, and **Findings & columns**; new submissions and account sign-in/registration open in clean modals/slide-overs (`+ New audit`, `+ New batch`, `Sign in`); and a sticky right-hand **On this page** outline tracks the active section with scroll-spy.
- **Full EN / PT-BR i18n:** Both interface chrome and deterministic rules-engine output (audit flags, severities, categories, and rules narratives) adapt to the selected locale.
- **Three distinct badge grammars:** Lifecycle (glyph + word), judgement (severity and risk-tier chips with a 4-bar rank glyph), and provenance (`Sample`, `Rules engine`, `AI-enriched`). Colour never carries meaning alone.
- **Design-system guardrails in CI:** [`frontend/tests/designSystem.test.ts`](frontend/tests/designSystem.test.ts) pins color tokens, typography scale, and self-hosted font loading.

## System Architecture & Audit Pipeline

### Production topology (GCP, `us-central1`)

```mermaid
flowchart LR
    user(["Browser"])

    subgraph gh["GitHub Actions"]
        ci["CI: gitleaks, ruff, mypy, pytest, eslint, tsc, vitest, Playwright E2E"]
        cd["CD: build, migrate, candidate deploy, smoke check, traffic shift"]
    end

    subgraph gcp["Google Cloud"]
        wif["Workload Identity Federation"]
        ar["Artifact Registry"]
        web["Cloud Run: quantis-web (nginx + React SPA)"]
        api["Cloud Run: quantis-api (FastAPI, 0-2 instances)"]
        tasks["Cloud Tasks"]
        sched["Cloud Scheduler (hourly sweep)"]
        gcs[("Cloud Storage (uploads, exports)")]
        sm["Secret Manager"]
        vertex["Vertex AI (Gemini)"]
    end

    neon[("Neon PostgreSQL 16")]

    user -->|HTTPS| web
    user -->|"JSON API + Bearer JWT"| api
    user -.->|"V4 signed URL download"| gcs
    api -->|asyncpg| neon
    api -->|"save, read, sign"| gcs
    api -->|"enqueue audit or batch"| tasks
    tasks -->|"OIDC callback"| api
    sched -->|"OIDC maintenance sweep"| api
    api -->|"structured JSON synthesis"| vertex
    sm -->|secrets| api
    cd -->|"OIDC token, no keys"| wif
    wif --> ar
    cd -->|"alembic upgrade head"| neon
    sm -->|"migration URL"| cd
    ar --> web
    ar --> api
```

Both Cloud Run services scale to zero (`min-instances=0`, `max-instances=2`). There is no Cloud SQL, Redis, Global HTTP Load Balancer, or Cloud Armor: the platform is architected to stay under $10/month. Locally (`ENV=local`), Cloud Storage swaps to `LOCAL_UPLOAD_DIR` and Cloud Tasks swaps to FastAPI `BackgroundTasks` behind the same interfaces.

### The four-stage audit pipeline

```mermaid
flowchart TD
    S1["1. Ingestion & Validation"]
    S2["2. Deterministic Rules Engine"]
    G1{"Vertex AI enabled<br/>and anomalies found?"}
    S3["3. Vertex AI Enrichment"]
    S4{"4. Numeric Consistency Guard<br/>all numerals verified?"}
    AI["AI-Enriched Report<br/>model prose + engine figures"]
    FB["Deterministic Fallback Report<br/>rules-engine prose + figures"]
    DB[("PostgreSQL 16<br/>findings, report, evaluation")]

    S1 --> S2 --> G1
    G1 -->|Yes| S3 --> S4
    G1 -->|"No, or clean batch"| FB
    S3 -.->|"timeout, error, invalid JSON"| FB
    S4 -->|Pass| AI
    S4 -->|"Unverified figure"| FB
    AI --> DB
    FB --> DB
```

| Stage | What happens | Guardrail / Guarantee |
| :--- | :--- | :--- |
| **1. Ingestion & Validation** | Enforces per-tier file size, row, and column caps; verifies magic bytes; checks XLSX archives against zip bombs; sanitizes headers and sniffs CSV delimiters; detects spreadsheet formula triggers (`=`, `+`, `-`, `@`). | Dangerous formula cells are neutralized with a leading `'` and stored as text strings; formula payloads are never sent to the LLM. |
| **2. Deterministic Rules Engine** | Runs Benford's Law (χ²) on eligible monetary columns, Tukey IQR fences, Modified Z-scores, exact & key-based duplicate detection, missing-value checks, and formula-injection rules; for batches, runs outlier, duplicate, round-number, threshold-splitting, and suspicious-description checks. | **Single source of truth.** Computes every finding, severity, financial exposure total, and 0–100 batch risk score deterministically in Python. |
| **3. Vertex AI Enrichment** | Sends only the top summarized findings (with formula payloads withheld) to `gemini-4-hydrogen` (`thinking_level=LOW`) using a strict Pydantic / JSON response schema to draft the executive narrative, risk patterns, and remediation plan. | Optional (`VERTEX_AI_ENABLED`). Any timeout, HTTP error, or malformed JSON falls back automatically without blocking the report. |
| **4. Numeric Consistency Guard** | Reconciles all counts and severities against Stage 2 and scans every numeral in the generated prose, per-finding explanations, and audit flags against a deterministic allow-list (totals, shares, statistics, rule constants, flagged values). | A single unverified figure rejects the model response and serves the deterministic fallback. The model can raise a batch risk tier, never lower it, and cannot self-authorize its own scores. |

## Key Engineering Highlights

- **Numeric Consistency Guard.** Before any model text is stored, every numeral in the narrative, per-finding explanations, and audit flags is verified at its written precision against an allow-list built strictly from deterministic results. One unverified figure falls back cleanly to the rules-engine report.
- **CSV / Excel formula injection neutralization.** Cells starting with `=`, `+`, `-`, or `@` are flagged as `CRITICAL` and stored with a leading `'` (while signed amounts like `-$1,200.00` and zero-balance `-` placeholders are exempt). XLSX formulas are inspected both as raw formulas and cached values so dangerous vectors (DDE, `HYPERLINK`, `WEBSERVICE`) are caught while benign formulas preserve computed values. Highlighted Excel exports never write live formula cells.
- **Keyless deployment with GitHub OIDC & Workload Identity Federation.** No static service-account keys or long-lived GCP secrets are stored in GitHub. CD builds both containers, runs expand-only Alembic migrations against Neon's direct endpoint (refusing `-pooler`), deploys tagged candidate revisions at 0% traffic, smoke-checks `/api/v1/health`, and only then shifts traffic.
- **Operational hardening (Features 005 & 006).** Hourly OIDC-authenticated Cloud Scheduler maintenance sweep (`POST /api/v1/internal/maintenance/sweep`) recovers stale jobs and purges expired demo accounts and refresh tokens; exports use a CORS-free JSON V4 signed-URL contract; rate limiting resolves client IPs right-to-left via `TRUSTED_PROXY_HOPS`; Cloud Tasks uses cached Google OIDC certs, deterministic task names, and a 600 s dispatch/request timeout.
- **Secure sessions & tenant isolation.** Argon2id password hashing (concurrency-bounded with a semaphore + timeout), 15-minute `HS256` access JWTs, and single-use 384-bit opaque refresh tokens stored as SHA-256 digests and rotated under `SELECT ... FOR UPDATE`. Demo sessions expire after 1 hour; cross-tenant reads always return `404`.
- **Contract-first API.** [`specs/openapi.yaml`](specs/openapi.yaml) is the canonical OpenAPI 3.1 contract: contract tests verify live responses and require generated `/openapi.json` to match structurally (**19 operations**, one `ErrorResponse` envelope with **17 error codes**).
- **Automated test & quality suite (enforced in CI):**
  - **Backend:** Unit, contract, and integration suites against real PostgreSQL 16 (`>= 93%` coverage gate in `pyproject.toml`), expand-only migration safety tests, plus `ruff check`, `ruff format --check`, and strict `mypy`.
  - **Frontend:** Vitest + React Testing Library suites (including i18n completeness, theme switching, and design-system token tests), `eslint --max-warnings 0`, strict `tsc --noEmit`, and **Playwright Chromium E2E** tests.

### Tech stack

| Layer | Technology |
| :--- | :--- |
| Backend ([`backend/`](backend)) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async + `asyncpg`), Alembic, Pydantic v2, PyJWT, `pwdlib[argon2]`, pandas, NumPy, openpyxl, `google-genai`, Google Cloud Storage & Cloud Tasks clients |
| Frontend ([`frontend/`](frontend)) | React 18, TypeScript 5 (strict), Vite 8, Tailwind CSS v4, React Router, Vitest + React Testing Library, Playwright E2E |
| Data | PostgreSQL 16 (Docker Compose locally, Neon Serverless in production), expand-only migrations in [`backend/alembic/versions/`](backend/alembic/versions) |
| Cloud (GCP) | Cloud Run (`us-central1`, scale-to-zero), Cloud Tasks, Cloud Scheduler, Cloud Storage (V4 signed URLs), Secret Manager, Artifact Registry, Vertex AI (`gemini-4-hydrogen` in `global`) |
| Delivery & Security | GitHub Actions ([`ci.yml`](.github/workflows/ci.yml), [`cd.yml`](.github/workflows/cd.yml)), Workload Identity Federation (OIDC), pre-commit (`gitleaks`, `ruff`), Dependabot |
| Dependencies | [`backend/pyproject.toml`](backend/pyproject.toml) + [`backend/uv.lock`](backend/uv.lock); [`frontend/package.json`](frontend/package.json) + [`frontend/package-lock.json`](frontend/package-lock.json) |

## Local Development & Quality Gates

**Prerequisites:** Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js ≥ 22.12, and Docker.

### 1. Database and environment configuration

```bash
# From the repository root
docker compose up -d postgres          # PostgreSQL 16 on 127.0.0.1:5432
cp .env.example .env                   # PowerShell: Copy-Item .env.example .env
```

Generate a random `JWT_SECRET_KEY` in `.env` (for example with `python -c "import secrets; print(secrets.token_urlsafe(64))"`). `.env` is git-ignored and read from the repository root. Use `127.0.0.1` instead of `localhost` for PostgreSQL on Windows to avoid ~2 s IPv6 connection delays.

Key environment variables (full list with defaults in [`.env.example`](.env.example)):

| Variable | Local default | Purpose |
| :--- | :--- | :--- |
| `ENV` | `local` | `local` uses `LOCAL_UPLOAD_DIR` + FastAPI `BackgroundTasks`; `production` uses GCS + Cloud Tasks |
| `DATABASE_URL` | `postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis` | Async SQLAlchemy connection string (`?ssl=require` on Neon in prod) |
| `JWT_SECRET_KEY` | *(generate random)* | HS256 JWT signing key and demo IP rate-limit salt (`>= 32` bytes in prod) |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON array of allowed browser origins |
| `VERTEX_AI_ENABLED` | `false` | When `false`, all reports use the deterministic engine with no GCP credentials needed |
| `VERTEX_MODEL_NAME` | `gemini-4-hydrogen` | Vertex AI model (`GCP_LOCATION=global`) when `VERTEX_AI_ENABLED=true` |
| `VITE_API_PROXY_TARGET` | *(unset)* | Optional frontend dev env var to proxy `/api` requests to a remote or local API |

> **Full Docker Compose stack:** You can also run Postgres, `quantis-api` (`:8000`), and `quantis-web` (`:5173`) together with `docker compose up --build`.

### 2. Backend API

```bash
cd backend
uv sync --frozen --extra dev           # creates backend/.venv from uv.lock
uv run alembic upgrade head            # applies backend/alembic/versions/0001–0004
uv run uvicorn app.main:app --reload --port 8000
```

Health check: `curl http://127.0.0.1:8000/api/v1/health`. Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`.

### 3. Frontend

```bash
cd frontend
npm ci
npm run dev                            # http://localhost:5173
```

Open `http://localhost:5173`. With `VERTEX_AI_ENABLED=false` (default), every report runs on the deterministic engine and no Google Cloud credentials are required.

### 4. Quality gates

These are the exact checks CI runs on every push and pull request:

```bash
# Backend (from backend/; DB-backed tests require the Postgres container running)
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests
uv run pytest --cov=app --cov-report=term-missing

# Frontend (from frontend/)
npm run lint
npx tsc --noEmit
npx vitest run
npm run build

# End-to-end (from frontend/; requires API on 127.0.0.1:8000 and web on localhost:5173)
npm run test:e2e
```

The backend test harness creates and drops its own `quantis_test` database per run, so avoid running two `pytest` processes concurrently. Install git hooks once per clone with `uvx pre-commit install`.

## API Surface

All routes live under `/api/v1` (**19 operations** in [`specs/openapi.yaml`](specs/openapi.yaml)). Errors always use one envelope: `{"detail": "...", "error_code": "..."}`.

| Area | Endpoints |
| :--- | :--- |
| System | `GET /health` |
| Auth | `POST /auth/register` · `POST /auth/login` · `POST /auth/demo` · `POST /auth/refresh` · `POST /auth/logout` · `GET /auth/me` |
| Spreadsheet audits | `POST /audits` · `GET /audits` · `GET /audits/{job_id}` · `GET /audits/{job_id}/report` · `GET /audits/{job_id}/executive-report` · `GET /audits/{job_id}/export` |
| Transaction batches | `POST /batches` · `GET /batches` · `GET /batches/{batch_id}` |
| Workers (Cloud Tasks, OIDC only) | `POST /internal/tasks/audit-jobs/{job_id}` · `POST /internal/tasks/batch-evaluations/{batch_id}` |
| Maintenance (Cloud Scheduler, OIDC only) | `POST /internal/maintenance/sweep` |

## Repository Layout

```text
.github/workflows/   ci.yml, cd.yml
backend/             FastAPI app (app/), Alembic migrations, tests/{unit,contract,integration}, Dockerfile
frontend/            React SPA (src/), Vitest suites (tests/), Playwright E2E (e2e/), Dockerfile + nginx.conf
specs/               openapi.yaml (canonical contract), domain.md, feature specs (001–006)
sample_data/         demo_ledger_anomalies.csv, a reference ledger with known findings
docs/screenshots/    EN and PT-BR README screenshots (Night Ledger dark mode)
docs/superpowers/    UI, localization, and operational polish design/plan docs
FRONTEND_DESIGN.md   the financial ledger design system specification
```

Development is spec-driven and test-first: each feature in `specs/` has a spec, plan, data model, contract, and task list, and tasks are delivered red-green-refactor with conventional commits referencing their task IDs.

## License

Licensed under the [Apache License 2.0](./LICENSE). See [NOTICE](./NOTICE) for attribution.
