<div align="center">

# Quantis Cloud

[English](README.md) · [Português (BR)](README.pt-BR.md)

**Financial anomaly detection where every number is computed, never generated.**

Upload a ledger or a batch of payments. A deterministic Python engine finds the duplicates, outliers, Benford's Law deviations, split payments and spreadsheet formula injection an auditor looks for first. Gemini then writes the executive summary, and it is never trusted with a single figure.

### [▶ Try the live demo](https://quantis-web-1025217367368.us-central1.run.app/) · one click, no sign-up

[![CI](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml)
[![CD](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

<img src="docs/screenshots/demo-tour.gif" alt="A tour of the demo: the landing page, the Q3 accounts-payable audit with its executive summary and $283,900.00 carried exposure, the Benford's Law chart, the findings table with a neutralized HYPERLINK formula, and the wire-disbursements batch scored 92.55 out of 100" width="880">

**Python 3.12 · FastAPI · PostgreSQL 16 · React 18 + TypeScript · Tailwind CSS v4 · Google Cloud Run · Vertex AI (Gemini)**

[Why it matters](#why-it-matters) ·
[By the numbers](#by-the-numbers) ·
[Live demo](#live-demo) ·
[Interface](#interface) ·
[Architecture](#architecture--audit-pipeline) ·
[Engineering](#engineering-highlights) ·
[Run it locally](#run-it-locally) ·
[API](#api-surface) ·
[Author](#author)

</div>

---

## Why it matters

- **AI that cannot invent a number.** Language models are good at explaining and bad at arithmetic. Here Python computes every count, total and score; Gemini only writes the prose around them, and any reply that states a figure the engine did not compute is thrown away and replaced by a rules-based report.
- **Real audit techniques, end to end.** Benford's Law, Tukey's IQR fences, modified Z-scores, duplicate and split-payment detection, and spreadsheet formula-injection defence, from file upload to a highlighted Excel workpaper.
- **Production-grade on a hobby budget.** Deployed on Google Cloud with keyless CI/CD, zero-downtime releases and scale-to-zero services, for under $10 a month.

## By the numbers

| 2,895 | 555 | ≥ 93% | 19 | 0 | < $10 |
| :---: | :---: | :---: | :---: | :---: | :---: |
| backend tests (unit, contract, integration on real PostgreSQL) | frontend tests (Vitest + React Testing Library), plus a Playwright E2E tour | backend coverage gate in CI | API operations, each checked against an OpenAPI 3.1 contract | static cloud keys (GitHub OIDC + Workload Identity Federation) | monthly cloud budget (Cloud Run scales to zero) |

## Live demo

> **https://quantis-web-1025217367368.us-central1.run.app/**
>
> Click **Explore 1-click demo**. No sign-up is needed: a one-hour demo session opens two preloaded spreadsheet audits and two transaction batches, and you can upload your own CSV or XLSX file.
>
> **English and Portuguese, light and dark.** The interface follows the browser's language; switch anytime with **EN / PT** in the header. Interface text and the rules engine's output (reports, flags, severities, thresholds) are translated; text written by Gemini is shown as the model wrote it. **Light**, **Dark (Night Ledger)** and **System** themes sit in the same header.
>
> **Scale-to-zero warm-up.** The API scales to zero when idle (a cold start takes about 15 s). Opening the page sends a lightweight `GET /api/v1/health` so the instance starts while you read; right after a long idle period the first click can still take a few seconds.

## Overview

Quantis Cloud audits financial spreadsheets (CSV / XLSX ledgers) and transaction batches for the anomalies an auditor looks for first: duplicates, statistical outliers, Benford's Law deviations, payments split under approval limits, and spreadsheet formula injection.

The system is built on one rule: **every number is computed, never generated.**

| Layer | Responsibility | Can it change a figure? |
| :--- | :--- | :--- |
| **Deterministic engine** (Python) | Parses and validates the file, runs Benford's Law (χ²) on eligible monetary columns, Tukey IQR fences, Modified Z-scores, exact and key-based duplicate detection, missing-value and formula-injection checks; for batches, applies outlier, duplicate, round-number, threshold-splitting, and suspicious-description rules. Computes counts, severities, financial exposure, and the 0–100 batch risk score. | **Yes.** It is the only source of truth. |
| **Generative enrichment** (Vertex AI Gemini) | Writes the executive narrative, risk patterns, remediation plan, and per-finding explanations from the engine's output. Optional (`VERTEX_AI_ENABLED`), default model `gemini-4-hydrogen` (`GCP_LOCATION=global`, `thinking_level=LOW`), JSON-schema constrained. Because Gemini 4 fixes sampling temperature at 1.0, determinism comes from Python reconciliation and the numeral guard rather than the model. | **No.** Its counts are overwritten, and its prose is rejected unless every numeral passes the Numeric Consistency Guard. |

If Vertex AI is disabled, times out, returns malformed output, or states a figure the engine did not compute, the API returns the **deterministic fallback** report instead. A report is never blocked on the model, and the UI always shows which engine wrote it.

## Interface

Shown below in **Dark Mode (Night Ledger)** with the **EN** locale and a report written by the rules engine (Light and System themes are one click away in the header):

| Landing page & sample ledger | Executive summary & carried total |
| :---: | :---: |
| [![Landing page in Night Ledger dark mode: the headline, the 1-click demo button, a sample ledger flagging entry 4413 as a possible duplicate of 4411, and the three core features](docs/screenshots/01-landing-en.png)](docs/screenshots/01-landing-en.png) | [![Executive summary of the Q3 accounts-payable audit: four rules-engine bullet points, the $283,900.00 calculated exposure over a double rule, the severity counts, and the On this page outline tracking the section](docs/screenshots/02-spreadsheet-audit-en.png)](docs/screenshots/02-spreadsheet-audit-en.png) |
| **Benford's Law internal tab & chart** | **Findings & columns internal tab** |
| [![Benford's Law tab on amount_usd in the Q3 sample: chi-square 329.93 against a 15.51 limit, highlighting the spike at leading digit 4 from invoices split under a $5,000 approval limit](docs/screenshots/03-benford-analysis-en.png)](docs/screenshots/03-benford-analysis-en.png) | [![Findings table with type and severity filters, the neutralized HYPERLINK formula-injection payload in monospace, outliers, duplicates and missing approvers](docs/screenshots/04-findings-columns-en.png)](docs/screenshots/04-findings-columns-en.png) |

| Transaction batches workspace |
| :---: |
| [![Q4 wire-disbursements batch: a 92.55 critical risk score on a banded 0–100 scale, $202,556.80 exposure in flagged payments, and the rules-engine assessment](docs/screenshots/05-transaction-batches-en.png)](docs/screenshots/05-transaction-batches-en.png) |

The UI is designed as a **modern financial audit ledger** (full design spec in [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)):

- **Light, Dark ("Night Ledger") & System themes:** Semantic Tailwind CSS v4 tokens (`@theme`) switch cleanly across canvas (`ledger`), raised (`surface`), and inset (`sunken`) layers with 1px hairlines and restrained depth.
- **Self-hosted variable typography** (zero third-party font requests): **Plus Jakarta Sans** for display headings and carried totals (`lnum tnum`), **DM Sans** for UI and body text, and **Roboto Mono** strictly for identifiers and neutralized formula payloads.
- **The carried total:** One large tabular figure over a 3px double rule per view (financial exposure or batch risk score), with smaller cents like a paper ledger.
- **Tabbed workspaces, slide-over submission & sticky outline:** Top-level module tabs separate **Spreadsheet audits** and **Transaction batches**; internal report tabs organize **Risks & remediation**, **Benford's Law**, and **Findings & columns**; new submissions and account sign-in/registration open in clean modals/slide-overs (`+ New audit`, `+ New batch`, `Sign in`); and a sticky right-hand **On this page** outline tracks the active section with scroll-spy.
- **Full EN / PT-BR i18n:** Interface text and the rules engine's output (reports, audit flags, severities, categories and thresholds) follow the selected locale; text written by Gemini is shown as the model wrote it.
- **Three distinct badge grammars:** Lifecycle (glyph + word), judgement (severity and risk-tier chips with a 4-bar rank glyph), and provenance (`Sample`, `Rules engine`, `AI-enriched`). Colour never carries meaning alone.
- **Design-system guardrails in CI:** [`frontend/tests/designSystem.test.ts`](frontend/tests/designSystem.test.ts) pins color tokens, typography scale, and self-hosted font loading.

## Architecture & audit pipeline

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

## Engineering highlights

- **Numeric Consistency Guard.** Before any model text is stored, every numeral in the narrative, the per-finding explanations and the audit flags is checked, at the precision it is written, against an allow-list built only from deterministic results. One unverified figure discards the model's reply and serves the rules-engine report instead.
- **Formula-injection defence.** Cells starting with `=`, `+`, `-` or `@` are flagged `CRITICAL` and stored as text behind a leading `'` (signed amounts such as `-$1,200.00` are exempt). XLSX formulas are inspected as written and as cached values, so DDE, `HYPERLINK` and `WEBSERVICE` payloads are caught, and the highlighted Excel export never writes a live formula. Formula payloads are never sent to the model.
- **Keyless, zero-downtime delivery.** GitHub Actions authenticates to Google Cloud through OIDC and Workload Identity Federation, so no service-account key exists anywhere. Each release runs expand-only database migrations, deploys a tagged candidate at 0% traffic, smoke-checks it, and only then shifts traffic.
- **Asynchronous, self-healing jobs.** Audits and batch evaluations run on Cloud Tasks with named, idempotent tasks and OIDC-verified callbacks; an hourly Cloud Scheduler sweep recovers stalled jobs, purges expired demo accounts and refresh tokens, and bounds what registered accounts store (30 days, the 25 newest audits and batches of each).
- **Secure sessions and tenant isolation.** Argon2id password hashing, 15-minute access JWTs, single-use rotating refresh tokens stored only as SHA-256 digests, per-IP rate limits that a spoofed `X-Forwarded-For` cannot reset, and `404` for any other tenant's data.
- **Contract-first API.** [`specs/openapi.yaml`](specs/openapi.yaml) is the canonical OpenAPI 3.1 contract: tests check live responses against it and require the generated `/openapi.json` to match it (19 operations, one `ErrorResponse` envelope, 18 error codes).
- **Bilingual by design, tested against real output.** The pt-BR translation of the rules engine's prose is tested against text the backend generates from the demo samples, so a wording change on the server fails the build instead of quietly showing English.
- **Load-tested at production size.** CI runs k6 against one API container limited to 1 GiB and 1 CPU: 20 users at work, a 100,000-row audit and export, then 80 users at once. A server error, a lost job, an out-of-memory kill or a response far over its target fails the build; an intended 429 does not.
- **Quality gates on every pull request:** `ruff`, strict `mypy` and `pytest` with a 93% coverage floor on the backend; `eslint --max-warnings 0`, strict `tsc`, Vitest and a Playwright end-to-end tour on the frontend; `gitleaks` in pre-commit.

### Tech stack

| Layer | Technology |
| :--- | :--- |
| Backend ([`backend/`](backend)) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async + `asyncpg`), Alembic, Pydantic v2, PyJWT, `pwdlib[argon2]`, pandas, NumPy, openpyxl, `google-genai`, Google Cloud Storage & Cloud Tasks clients |
| Frontend ([`frontend/`](frontend)) | React 18, TypeScript 5 (strict), Vite 8, Tailwind CSS v4, React Router, Vitest + React Testing Library, Playwright E2E |
| Data | PostgreSQL 16 (Docker Compose locally, Neon Serverless in production), expand-only migrations in [`backend/alembic/versions/`](backend/alembic/versions) |
| Cloud (GCP) | Cloud Run (`us-central1`, scale-to-zero), Cloud Tasks, Cloud Scheduler, Cloud Storage (V4 signed URLs), Secret Manager, Artifact Registry, Vertex AI (`gemini-4-hydrogen` in `global`) |
| Delivery & Security | GitHub Actions ([`ci.yml`](.github/workflows/ci.yml), [`cd.yml`](.github/workflows/cd.yml)), Workload Identity Federation (OIDC), pre-commit (`gitleaks`, `ruff`), Dependabot |
| Dependencies | [`backend/pyproject.toml`](backend/pyproject.toml) + [`backend/uv.lock`](backend/uv.lock); [`frontend/package.json`](frontend/package.json) + [`frontend/package-lock.json`](frontend/package-lock.json) |

## Run it locally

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

These are the checks CI runs on every pull request to `main` and every push to `main`:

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

# Load (from backend/; requires only Docker and Python 3.12; about 3 minutes)
docker build -t quantis-api .
python -m scripts.load_test --image quantis-api
```

On a pull request, the load test runs only when `backend/`, `sample_data/` or `ci.yml` changed; on `main` it always runs.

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
backend/             FastAPI app (app/), Alembic migrations, tests/{unit,contract,integration}, k6 scenarios (load/), Dockerfile
frontend/            React SPA (src/), Vitest suites (tests/), Playwright E2E (e2e/), Dockerfile + nginx.conf.template
specs/               openapi.yaml (canonical contract), domain.md, feature specs (001–006)
sample_data/         demo_ledger_anomalies.csv, a reference ledger with known findings
docs/screenshots/    the demo tour GIF and EN / PT-BR screenshots (Night Ledger dark mode)
docs/superpowers/    UI, localization, and operational polish design/plan docs
FRONTEND_DESIGN.md   the financial ledger design system specification
```

Development is spec-driven and test-first: each feature in `specs/` has a spec, plan, data model, contract, and task list, and tasks are delivered red-green-refactor with conventional commits referencing their task IDs.

## Author

Built by **Jose Vitor** · [GitHub @Jos3Vitor34](https://github.com/Jos3Vitor34)

## License

Licensed under the [Apache License 2.0](./LICENSE). See [NOTICE](./NOTICE) for attribution.
