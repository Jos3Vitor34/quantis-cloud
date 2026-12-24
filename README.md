<div align="center">

# Quantis Cloud

[English](README.md) · [Português (BR)](README.pt-BR.md)

**Financial anomaly detection where every number is computed, never generated.**

A Python engine audits spreadsheets and payment batches for the duplicates, outliers, split payments and hidden formulas an auditor looks for first. Gemini only writes the summary, and any reply with a figure the engine did not compute is thrown away.

### [▶ Try the live demo](https://quantis-web-1025217367368.us-central1.run.app/) · one click, no sign-up

[![CI](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml)
[![CD](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml)
[![Backend coverage floor](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FJos3Vitor34%2Fquantis-cloud%2Fmain%2Fbackend%2Fpyproject.toml&query=%24.tool.coverage.report.fail_under&prefix=%E2%89%A5%20&suffix=%25&label=coverage&color=brightgreen)](#tests-quality-and-cicd)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FJos3Vitor34%2Fquantis-cloud%2Fmain%2Fbackend%2Fpyproject.toml&label=python)](backend/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

<img src="docs/screenshots/demo-tour.gif" alt="A tour of the demo: the landing page, the Q3 accounts-payable audit with its executive summary and $283,900.00 carried exposure, the Benford's Law chart, the findings table with a neutralized HYPERLINK formula, and the wire-disbursements batch scored 92.55 out of 100" width="880">

[Problem and solution](#the-problem-and-the-solution) ·
[Screens](#screens) ·
[Architecture](#architecture-and-data-flow) ·
[Trade-offs](#technical-decisions-and-trade-offs) ·
[Run it locally](#run-it-locally) ·
[Tests and CI/CD](#tests-quality-and-cicd) ·
[Roadmap](#roadmap)

</div>

---

## The problem and the solution

**The problem.** The entries an auditor needs to find look normal one at a time: an invoice paid twice, a purchase split to stay under an approval limit, a formula hidden in a memo field. A language model explains such findings well but does arithmetic badly, and an audit summary with one wrong total is worse than no summary.

**The solution.** Quantis Cloud takes a ledger (CSV or XLSX) or a batch of payments and splits the work in two:

| Part | What it does | Can it change a number? |
| :--- | :--- | :--- |
| **Rules engine** (Python) | Benford's Law, Tukey's IQR fences, modified Z-scores, exact and partial duplicates, missing values and formula injection. For payment batches, also round amounts, payments split under a limit and suspicious descriptions. It computes every count, severity, total and risk score. | Yes. Counts and totals come only from here. |
| **Gemini** (Vertex AI, optional) | Writes the executive summary, the risk patterns and the action plan from what the engine found. | No count or total. It can raise a batch's risk score, never lower it, and every figure in its text is checked against the engine's results. |

A ledger can come in either number format, `1,234.56` or `1.234,56`, with column names in English or Portuguese: each column is read in the format its own values show.

If the model is off, slow, or states a figure that the engine did not compute, the user gets a report written by the rules engine instead. The screen always says which one wrote it.

## Screens

The demo opens two audited spreadsheets and two payment batches. To try an upload, use [`demo_ledger_anomalies.csv`](sample_data/demo_ledger_anomalies.csv), and please do not send real financial data ([security policy](SECURITY.md)). The demo is available in English and Portuguese, in light and dark themes. After a long idle period the first click can take a few seconds, because the API scales to zero.

| Landing page & sample ledger | Executive summary & carried total |
| :---: | :---: |
| [![Landing page in Night Ledger dark mode: the headline, the 1-click demo button, a sample ledger flagging entry 4413 as a possible duplicate of 4411, and the three core features](docs/screenshots/01-landing-en.png)](docs/screenshots/01-landing-en.png) | [![Executive summary of the Q3 accounts-payable audit: four rules-engine bullet points, the $283,900.00 calculated exposure over a double rule, the severity counts, and the On this page outline tracking the section](docs/screenshots/02-spreadsheet-audit-en.png)](docs/screenshots/02-spreadsheet-audit-en.png) |
| **Benford's Law internal tab & chart** | **Findings & columns internal tab** |
| [![Benford's Law tab on amount_usd in the Q3 sample: chi-square 329.93 against a 15.51 limit, highlighting the spike at leading digit 4 from invoices split under a $5,000 approval limit](docs/screenshots/03-benford-analysis-en.png)](docs/screenshots/03-benford-analysis-en.png) | [![Findings table with type and severity filters, the neutralized HYPERLINK formula-injection payload in monospace, outliers, duplicates and missing approvers](docs/screenshots/04-findings-columns-en.png)](docs/screenshots/04-findings-columns-en.png) |

| Transaction batches workspace |
| :---: |
| [![Q4 wire-disbursements batch: a 92.55 critical risk score on a banded 0–100 scale, $202,556.80 exposure in flagged payments, and the rules-engine assessment](docs/screenshots/05-transaction-batches-en.png)](docs/screenshots/05-transaction-batches-en.png) |

The interface follows a ledger design system, described in [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md) and enforced by [a test](frontend/tests/designSystem.test.ts).

## Architecture and data flow

```mermaid
flowchart LR
    user(["Browser"])

    subgraph gh["GitHub Actions"]
        ci["CI: gitleaks, ruff, mypy, pytest, eslint, tsc, vitest, Playwright, k6"]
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

What happens to a spreadsheet, from upload to report:

```mermaid
flowchart TD
    S1["1. Ingestion & Validation"]
    S2["2. Deterministic Rules Engine"]
    G1{"Vertex AI enabled?"}
    S3["3. Vertex AI Enrichment"]
    S4{"4. Numeric Consistency Guard<br/>all numerals verified?"}
    AI["AI-Enriched Report<br/>model prose + engine figures"]
    FB["Deterministic Fallback Report<br/>rules-engine prose + figures"]
    DB[("PostgreSQL 16<br/>findings, report")]

    S1 --> S2 --> G1
    G1 -->|Yes| S3 --> S4
    G1 -->|No| FB
    S3 -.->|"timeout, error, invalid JSON"| FB
    S4 -->|Pass| AI
    S4 -->|"Unverified figure"| FB
    AI --> DB
    FB --> DB
```

1. **Validation.** File size and real file type are checked before anything is stored, and XLSX files that would expand past the memory limit are refused. Row and column limits apply while the file is read.
2. **Rules engine.** Runs in a background job. Findings and totals go to PostgreSQL.
3. **Gemini.** Receives a summary of the top findings, never the file, and must answer in a fixed JSON schema.
4. **Number check.** One figure that does not match the engine's results discards the whole reply.

Payment batches go through the same three stages (rules, model, number check), with rules of their own. A batch with no findings skips the model.

### Main technologies

| Technology | Why it is here |
| :--- | :--- |
| **Python 3.12 + FastAPI + Pydantic v2** | The types that validate requests also generate the OpenAPI document, so tests can compare it with the contract. |
| **NumPy + openpyxl** | Fast statistics, and access to each cell's formula as well as its value, which formula-injection detection needs. |
| **PostgreSQL 16 + SQLAlchemy 2.0 (async)** | Transactions and row locks: a refresh token can be used only once, and a finished job cannot be overwritten. |
| **React 18 + TypeScript (strict) + Tailwind CSS v4** | API types are explicit, and a missing translation fails the type check. |
| **Cloud Run, Cloud Tasks, Cloud Storage, Cloud Scheduler** | They bill by use and cost almost nothing while idle, which keeps the project under $10 a month. |
| **Vertex AI (Gemini)** | Answers in a JSON schema and uses the service account's identity, so there is no API key to leak. |
| **GitHub Actions + Workload Identity Federation** | Deploys without any stored cloud key. |

## Technical decisions and trade-offs

| Decision | Why | What it costs |
| :--- | :--- | :--- |
| **One wrong figure discards the model's whole reply** | A reader cannot tell which number in a fluent paragraph is invented. | Some good text is lost, and the user gets the plainer rules-engine report. |
| **Cloud Tasks**, not Pub/Sub or Celery + Redis | Each job has exactly one worker, so there is nothing to fan out. Naming the task after the job stops duplicates, and there is no Redis to pay for while idle. | Local runs use FastAPI background tasks, so the real queue is only exercised in production. |
| **Scale to zero, at most 2 instances** | Traffic is rare, and the cap also limits what abuse can cost. | A cold start takes about 15 s. The page wakes the API as soon as it loads. |
| **Neon**, not Cloud SQL | Cloud SQL bills by the hour even when idle. | Free-plan limits. The health check avoids the database so that Neon can sleep. |
| **Rate limits in memory**, not in Redis | No extra service and no database query per request. | With two instances a client can reach twice the limit, and a restart clears the counters. |
| **Tokens in browser memory**, not cookies | The site and the API are on different `run.app` domains, where browsers restrict cookies. No token is left in `localStorage` for a script to steal. | Reloading the page signs the user out. |
| **Migrations only add** | They run before the new version takes traffic, so the old version must keep working. | Removing a column takes two releases. |
| **OpenAPI contract written by hand, before the code** | The API is designed before it is built, and tests fail when the two differ. | Each API change is written twice. |

### Security

- **Formula injection:** cells that start with `=`, `+`, `-` or `@` are flagged and stored as text (signed numbers and ordinary XLSX formulas such as `=SUM(...)` are not flagged), and the Excel export never contains a live formula. Formula contents are not sent to the model.
- **Sessions:** Argon2id passwords, 15-minute access tokens, and single-use refresh tokens stored only as hashes. Reusing a spent refresh token ends every session that came from it, and no session lasts more than 30 days without a new sign-in. Users can sign out of every device at once, and changing the password signs out all the others.
- **Isolation:** another user's data returns `404`, and request limits apply per IP address (per `/64` network on IPv6). Ten failed sign-ins in 15 minutes block further attempts on that account, wherever they come from.
- **AI cost:** the whole project has a daily cap on model calls, counted in PostgreSQL so that it holds across instances. A call that cannot be counted is not made, and the rules engine writes the report.
- **Memory:** every request body has a size limit that applies before it is parsed, and XLSX files are also limited while they are read, because a small file can expand enough to take a server down.

To report a vulnerability, see [`SECURITY.md`](SECURITY.md).

## Run it locally

No cloud account is needed: with the defaults, files stay on disk and the rules engine writes every report.

### With Docker only

```bash
git clone https://github.com/Jos3Vitor34/quantis-cloud.git
cd quantis-cloud
cp .env.example .env                                         # PowerShell: Copy-Item .env.example .env
docker compose build
docker compose run --rm quantis-api alembic upgrade head     # creates the tables
docker compose up -d
```

- App: **http://localhost:5173**
- Swagger: **http://localhost:8000/docs**

`docker compose down` stops everything and keeps the database.

### For development

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.12 or later, and Docker for PostgreSQL. After the clone and the `.env` file above:

```bash
docker compose up -d postgres

# Terminal 1: API on http://127.0.0.1:8000
cd backend
uv sync --frozen --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000

# Terminal 2: app on http://localhost:5173
cd frontend
npm ci
npm run dev
```

[`.env.example`](.env.example) explains every variable. To use Gemini, set `VERTEX_AI_ENABLED=true` and `GCP_PROJECT_ID`, then run `gcloud auth application-default login`.

## Tests, quality and CI/CD

| ~3,100 | ~600 | ≥ 93% | 21 |
| :---: | :---: | :---: | :---: |
| backend tests, with a real PostgreSQL | frontend tests, plus an end-to-end tour in a browser | backend coverage, or the build fails | API operations checked against the OpenAPI contract |

```bash
# Backend, from backend/ (needs the postgres container)
uv run pytest --cov=app
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

# Frontend, from frontend/
npx vitest run
npm run lint && npx tsc --noEmit && npm run build

# Load test, from backend/ (about 3 minutes)
docker build -t quantis-api . && python -m scripts.load_test --image quantis-api
```

**CI**, on every pull request:

- lint, strict types, tests, the production build and a secret scan (`gitleaks`);
- a Playwright tour of the demo, which fails on any browser console error;
- a k6 load test against one container with production's 1 GiB and 1 CPU: 20 users at work, a 100,000-row audit, then 80 users at once. In pull requests it runs only when the backend changes.

**CD**, after CI passes on `main`:

1. Builds the images and runs the migrations.
2. Deploys the new version with no traffic and checks that it answers.
3. Moves the traffic over. If the check fails, users stay on the old version.

## Roadmap

- **Benford's Law on the first two digits**, to point at amounts just under an approval limit (4,600 to 4,999) and not only at "too many 4s".
- **Reports in the reader's language.** Text written by Gemini is in English even when the interface is in Portuguese.

## API and repository

All routes are under `/api/v1`, and every error has the same shape: `{"detail": "...", "error_code": "..."}`. The full contract is [`specs/openapi.yaml`](specs/openapi.yaml).

| Area | Endpoints |
| :--- | :--- |
| System | `GET /health` |
| Auth | `POST /auth/register` · `POST /auth/login` · `POST /auth/demo` · `POST /auth/refresh` · `POST /auth/logout` · `POST /auth/logout-all` · `POST /auth/change-password` · `GET /auth/me` |
| Spreadsheet audits | `POST /audits` · `GET /audits` · `GET /audits/{job_id}` · `GET /audits/{job_id}/report` · `GET /audits/{job_id}/executive-report` · `GET /audits/{job_id}/export` |
| Transaction batches | `POST /batches` · `GET /batches` · `GET /batches/{batch_id}` |
| Workers (Cloud Tasks, OIDC only) | `POST /internal/tasks/audit-jobs/{job_id}` · `POST /internal/tasks/batch-evaluations/{batch_id}` |
| Maintenance (Cloud Scheduler, OIDC only) | `POST /internal/maintenance/sweep` |

```text
.github/workflows/   ci.yml, cd.yml
backend/             FastAPI app (app/), Alembic migrations, tests/{unit,contract,integration}, k6 scenarios (load/), Dockerfile
frontend/            React SPA (src/), Vitest suites (tests/), Playwright E2E (e2e/), Dockerfile + nginx.conf.template
specs/               openapi.yaml (canonical contract), domain.md, feature specs (001–006)
sample_data/         demo_ledger_anomalies.csv, a reference ledger with known findings
docs/screenshots/    the demo tour GIF and EN / PT-BR screenshots (Night Ledger dark mode)
docs/superpowers/    design notes and plans for work outside the numbered features
SECURITY.md          how to report a vulnerability, and the rules for testing the demo
FRONTEND_DESIGN.md   the financial ledger design system specification
```

Each feature starts as a specification in `specs/` and is built test-first.

## Author

Built by **Jose Vitor** · [LinkedIn](https://www.linkedin.com/in/jose-vitor-ferreira/) · [josevitorferreir@gmail.com](mailto:josevitorferreir@gmail.com) · [GitHub](https://github.com/Jos3Vitor34)

## License

[Apache License 2.0](./LICENSE). See [NOTICE](./NOTICE) for attribution.
