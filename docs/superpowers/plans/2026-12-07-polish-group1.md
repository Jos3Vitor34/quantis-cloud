# Polish, group 1 — Implementation Plan

> **Delivered** in PR #7 (`71fa1b1` to `0399666`) and in production. The boxes were ticked on 2026-12-26, from the
> commits and the code: nobody had ticked them during the work.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the code-only polish gaps (spoofable client IP, missing CSP/HSTS, no Dependabot, silent sweep, no E2E, no coverage floor, `AuthError` misnomer, no link previews, stale demo samples) without changing the API contract.

**Architecture:** Small, independent changes in the existing FastAPI backend, the nginx-served Vite frontend and the two GitHub workflows. The E2E suite runs Playwright Test against the real nginx image plus a local uvicorn, so the CSP is exercised as deployed.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy 2.0 / pytest; React 18 / Vite / Vitest; nginx-unprivileged 1.27; `@playwright/test`; GitHub Actions; Dependabot.

**Spec:** `docs/superpowers/specs/2026-12-07-polish-group1-design.md` (includes `agy`'s five approval notes).

## Global Constraints

- No change to `specs/` and no change to the generated OpenAPI document: every contract test passes untouched.
- TDD (CLAUDE.md §4): a Red commit that fails on the expected assertion, then Green. Config-only tasks are verified by gates.
- Commit scope names the item: `fix(rate-limit): [P1] ...`, `test(...)`, `feat(...)`, `chore(...)`. End every message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- §5 gates for the area touched before each commit. Backend tools: `..\.venv\Scripts\python.exe -m pytest|ruff|mypy` from `backend/`. Never run two pytest processes on the DB at once.
- Local services on `127.0.0.1`; the browser origin is `http://localhost:5173` (CORS).
- Workflow actions only at the majors `test_cicd_workflows.py::FIRST_NODE_24_MAJOR` lists (checkout v5, setup-node v5, setup-uv v7); permissions stay read-only.

## Review Focus

1. `X-Forwarded-For` with blanks or a trailing comma (`"198.51.100.1, "`) → blanks dropped, rightmost real entry used (test in Task 1).
2. Fewer forwarded entries than `TRUSTED_PROXY_HOPS` → socket peer, never an `IndexError` (Task 1).
3. `VITE_API_BASE_URL` with a path or trailing slash (`https://api.example.com/v1/`) → CSP gets exactly `https://api.example.com` (Task 6).
4. The stale-sample DELETE never removes a user's own audit or batch, and the fast path performs no write (Task 4).
5. React `style={{...}}` bars in `BenfordChart` / `BatchAnomalyPanel` render under the CSP with no console error (Task 8).

---

### Task 1: [P1] Client IP from the right of `X-Forwarded-For`

**Files:**
- Modify: `backend/app/core/rate_limit.py:97-104` (`resolve_client_ip`)
- Modify: `backend/app/core/config.py` (new setting), `.env.example`
- Test: `backend/tests/unit/test_auth_service.py:283-290`, `backend/tests/unit/test_config.py`, `backend/tests/integration/test_auth_endpoints.py:127-139` and `:585-597`

**Interfaces:**
- Produces: `Settings.TRUSTED_PROXY_HOPS: int = Field(1, ge=1, le=10)`; `resolve_client_ip(request) -> str` (signature unchanged).

- [x] **Step 1: Write the failing tests**
  - Replace `test_on_cloud_run_the_first_forwarded_hop_is_used` with `test_on_cloud_run_the_hop_appended_by_the_front_end_is_used`: ENV=staging, header `"203.0.113.66, 198.51.100.9"` → `"198.51.100.9"`.
  - `test_blank_forwarded_entries_are_ignored`: `"198.51.100.9, , "` → `"198.51.100.9"`.
  - `test_trusted_proxy_hops_counts_from_the_right`: `TRUSTED_PROXY_HOPS=2`, `"203.0.113.66, 198.51.100.9, 10.0.0.1"` → `"198.51.100.9"`.
  - `test_fewer_forwarded_entries_than_trusted_hops_falls_back_to_the_socket`: hops=2, `"198.51.100.9"`, client `("10.0.0.1", 5000)` → `"10.0.0.1"`.
  - `test_config.py`: default 1; 0 and 11 rejected; `.env.example` parity (the existing parity test covers it once the key is added).
  - Integration (both tests): second request becomes `{"X-Forwarded-For": "203.0.113.66, 198.51.100.1"}` (a spoofed left entry, same client) → still 429; `"198.51.100.2"` → 200. Add `test_a_spoofed_leftmost_forwarded_entry_does_not_reset_the_budget` asserting `(200, 429)` for `"198.51.100.1"` then `"10.9.9.9, 198.51.100.1"`.
- [x] **Step 2: Run, expect FAIL** — `pytest tests/unit/test_auth_service.py -k "forwarded or hop" tests/unit/test_config.py -v`: the hop tests fail on the returned IP; config fails on the missing attribute.
- [x] **Step 3: Commit Red** — `test(rate-limit): [P1] pin client ip to the front end's appended hop`
- [x] **Step 4: Implement.** Split on `,`, strip, drop empties; if `len(hops) >= n` return `hops[-n]`, else fall through to the socket peer. Rewrite the comment: Cloud Run keeps the client's header and appends the observed IP on the right. Add `TRUSTED_PROXY_HOPS=1` to `.env.example` with a one-line comment.
- [x] **Step 5: Run, expect PASS** — the two modules above plus `tests/integration/test_auth_endpoints.py -k "forwarded or per_client"`.
- [x] **Step 6: Commit Green** — `fix(rate-limit): [P1] read the client ip from the right of x-forwarded-for`

### Task 2: [P7] Rename `AuthError` to `AppError`

**Files:** every `backend/**/*.py` that names `AuthError` (12 app files, 8 test files; `grep -rl AuthError backend --include=*.py`).

**Interfaces:**
- Produces: `app.core.exceptions.AppError(error_code, detail, *, status_code=401, headers=None)` — same constructor; no `AuthError` alias remains.

- [x] **Step 1:** Replace the identifier everywhere (whole word), including the handler name in `main.py` if it embeds the word (e.g. `auth_error_handler` → `app_error_handler`).
- [x] **Step 2:** `grep -rn "AuthError" backend --include=*.py` → no output.
- [x] **Step 3:** Gates: `ruff check .`, `ruff format --check .`, `mypy app tests`, full `pytest` → all pass, same count as before.
- [x] **Step 4: Commit** — `refactor(core): [P7] rename AuthError to AppError`

### Task 3: [P4] Log the sweep's counters

**Files:**
- Modify: `backend/app/services/maintenance_service.py:75-82`
- Test: `backend/tests/unit/test_maintenance_service.py`

**Interfaces:** none new.

- [x] **Step 1: Write the failing test** `test_a_sweep_logs_its_counters_at_info` (`caplog.set_level(logging.INFO, logger="app.services.maintenance_service")`): exactly one record with `record.event == "maintenance_sweep_completed"`, level INFO, attributes `recovered_audit_jobs`, `recovered_batch_evaluations`, `deleted_demo_users`, `deleted_refresh_tokens`, `deleted_local_files` equal to the returned response's fields, and each count appearing in `record.getMessage()`. Use the module's existing fixtures/fakes for session and storage.
- [x] **Step 2: Run, expect FAIL** (no such record). **Commit Red** — `test(maintenance): [P4] require an info record of the sweep's counters`
- [x] **Step 3: Implement**: build the response first, then `logger.info("Maintenance sweep completed: ...", ..., extra={"event": ..., **counters})`, then return it.
- [x] **Step 4: Run, expect PASS**; **Commit Green** — `feat(maintenance): [P4] log the sweep's counters`

### Task 4: [P9] Versioned demo samples

**Files:**
- Modify: `backend/app/services/demo_seed.py:31-58, 245, 304-327`; `backend/app/services/batch_anomaly_service.py:1078, 1122-1123, 1231, 1303-1320`
- Test: `backend/tests/unit/test_demo_seed.py`, `backend/tests/unit/test_batch_anomaly_service.py` (sample section), integration tests that seed samples (`tests/integration/test_audit_endpoints.py` / `test_batch_endpoints.py` — add to whichever already covers seeding).

**Interfaces:**
- Produces: `demo_seed.SAMPLE_SEED_VERSION: int = 1`; `batch_anomaly_service.SAMPLE_SEED_VERSION: int = 1`; `demo_seed.sample_fingerprint() -> str` and `batch_anomaly_service.sample_fingerprint() -> str` (SHA-256 hex of `_sample_rows()`).
- Ids: `uuid5(SAMPLE_NAMESPACE, f"v{SAMPLE_SEED_VERSION}:{filename}")` / `f"v{SAMPLE_SEED_VERSION}:{batch_name}"`.

- [x] **Step 1: Write the failing tests**
  - `test_sample_ids_are_uuid5_of_the_seed_version_and_filename` (replaces the filename-only test); batch equivalent.
  - `test_sample_fingerprint_is_pinned` (both modules): `assert sample_fingerprint() == "<hex>"`, failure message `"Sample output changed: bump SAMPLE_SEED_VERSION and re-pin this fingerprint."`. Get the hex by running the implementation once; it is deterministic.
  - Integration `test_seeding_replaces_samples_of_an_older_seed_version`: insert a sample job row with the old id `uuid5(SAMPLE_NAMESPACE, filename)` (`user_id=None, is_sample=True`) plus one anomaly; also a standard user's own job. Call `ensure_demo_sample_audits` → old sample and its anomaly gone, current samples present, the user's job untouched. Batch equivalent with `ensure_demo_sample_batches`.
  - Integration `test_seeding_is_a_read_when_every_sample_is_present`: seed once, then count statements on the second call (SQLAlchemy `before_cursor_execute` listener on the session's connection) → only `SELECT` statements.
- [x] **Step 2: Run, expect FAIL** (id mismatch, missing `sample_fingerprint`, old row kept). **Commit Red** — `test(demo): [P9] version the demo samples and replace stale ones`
- [x] **Step 3: Implement**
  - `sample_fingerprint()`: `json.dumps(rows, sort_keys=True, default=str)` over `_sample_rows()` after rounding every float to 9 decimal places (recursive helper), so Windows and Linux agree; `hashlib.sha256(...).hexdigest()`.
  - In each `ensure_*`, **after** the `present == len(ids)` early return and before the inserts: `delete(AuditJob).where(AuditJob.is_sample.is_(True), AuditJob.id.not_in(SAMPLE_JOB_IDS))` (batches: `TransactionBatchEvaluation`, `SAMPLE_BATCH_IDS`); anomalies go by `ON DELETE CASCADE`. Same commit as the inserts.
- [x] **Step 4: Run, expect PASS** — the two unit modules and the touched integration modules.
- [x] **Step 5: Commit Green** — `feat(demo): [P9] version the demo samples and drop stale ones on seeding`

### Task 5: [P3, P6] Dependabot and the coverage floor

**Files:**
- Create: `.github/dependabot.yml`
- Modify: `backend/pyproject.toml` (`[tool.coverage.report] fail_under = 93`)
- Test: `backend/tests/unit/test_cicd_workflows.py`

**Interfaces:** none.

- [x] **Step 1: Write the failing tests**
  - `test_dependabot_updates_every_ecosystem_weekly`: parse `.github/dependabot.yml`; `version == 2`; the set of `(package-ecosystem, directory)` is exactly `{("uv","/backend"), ("npm","/frontend"), ("github-actions","/"), ("docker","/backend"), ("docker","/frontend")}`; each has `schedule.interval == "weekly"` and `open-pull-requests-limit == 5`; each has a group whose `update-types == ["minor", "patch"]`.
  - `test_backend_coverage_has_a_floor`: `tomllib` on `backend/pyproject.toml` → `tool.coverage.report.fail_under == 93`.
- [x] **Step 2: Run, expect FAIL** (file missing / key missing). **Commit Red** — `test(ci): [P3][P6] require dependabot and a coverage floor`
- [x] **Step 3: Implement** both files (check the `uv` ecosystem name against current Dependabot docs via Context7 or GitHub docs first).
- [x] **Step 4: Verify** — the two tests pass; full `pytest --cov=app` still passes (coverage ≥ 93).
- [x] **Step 5: Commit Green** — `chore(ci): [P3][P6] add dependabot and a 93% coverage floor`

### Task 6: [P2] CSP and HSTS rendered from the API origin

**Files:**
- Create: `frontend/nginx.conf.template` (from `nginx.conf`, with `__API_ORIGIN__`), `frontend/scripts/render-nginx-conf.mjs`
- Delete: `frontend/nginx.conf`
- Modify: `frontend/Dockerfile`, `frontend/tsconfig.json` / eslint scope if the `.mjs` needs it
- Test: `frontend/tests/renderNginxConf.test.ts`

**Interfaces:**
- Produces: `export function apiOrigin(apiBaseUrl: string | undefined): string` (`new URL(x).origin`; unset/empty → `"http://localhost:8000"`; non-http(s) or unparsable → throws) and `export function renderNginxConf(template: string, apiBaseUrl: string | undefined): string` (replaces every `__API_ORIGIN__`; throws if the token is absent). The CLI part (`node scripts/render-nginx-conf.mjs <template> <out>`) reads `process.env.VITE_API_BASE_URL`. Using `URL.origin` instead of `sed` satisfies `agy`'s note 2 (strict `scheme://host[:port]`) without shell quoting.

- [x] **Step 1: Write the failing tests** (`renderNginxConf.test.ts`)
  - `apiOrigin("https://api.example.com/v1/")` → `"https://api.example.com"`; `"http://127.0.0.1:8000"` → same; `undefined` and `""` → `"http://localhost:8000"`; `"javascript:alert(1)"` and `"not a url"` throw.
  - `renderNginxConf` on the real template (read with `fs`): output contains `connect-src 'self' https://api.example.com;`, `style-src 'self'; style-src-attr 'unsafe-inline'`, `frame-ancestors 'none'`, `object-src 'none'`, `Strict-Transport-Security "max-age=31536000; includeSubDomains" always`, keeps the three existing headers, contains no `__API_ORIGIN__`; every `add_header` line ends with `always;`.
- [x] **Step 2: Run** `npx vitest run tests/renderNginxConf.test.ts` → FAIL (module missing). **Commit Red** — `test(web): [P2] pin the rendered csp and hsts headers`
- [x] **Step 3: Implement.** CSP value exactly: `default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' __API_ORIGIN__; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'`. Dockerfile build stage, after `npm run build`: `RUN node scripts/render-nginx-conf.mjs nginx.conf.template /app/nginx.conf`; runtime stage copies `--from=build /app/nginx.conf`.
- [x] **Step 4: Verify** — vitest, eslint, tsc pass; `docker build --build-arg VITE_API_BASE_URL=https://api.example.com/v1/ -t quantis-web-csp frontend`, run it, `curl -sI http://127.0.0.1:8081/` shows both headers with `https://api.example.com`. Also build without the arg → `http://localhost:8000`.
- [x] **Step 5: Commit Green** — `feat(web): [P2] serve csp and hsts rendered from the api origin`

### Task 7: [P8] Description and Open Graph tags

**Files:**
- Create: `frontend/vite/siteMeta.ts`, `frontend/public/og-image.png` (1200×630)
- Modify: `frontend/index.html` (description), `frontend/vite.config.ts` (plugin), `frontend/tsconfig.json` (`include` adds `vite`), `frontend/Dockerfile` (`ARG VITE_SITE_URL`), `.github/workflows/cd.yml` (`--build-arg VITE_SITE_URL="$SITE_URL"`, env `SITE_URL: ${{ vars.SITE_URL }}`, optional — no error when empty)
- Test: `frontend/tests/siteMeta.test.ts`, `backend/tests/unit/test_cicd_workflows.py`

**Interfaces:**
- Produces: `export const SITE_DESCRIPTION: string`; `export function siteMetaTags(siteUrl: string | undefined): string` (empty string when unset/blank; otherwise `og:type website`, `og:title "Quantis Cloud"`, `og:description`, `og:url` = siteUrl without trailing slash + `/`, `og:image` = `<origin>/og-image.png`, `og:image:width 1200`, `og:image:height 630`, `twitter:card summary_large_image`; attribute values HTML-escaped); `export function siteMetaPlugin(siteUrl: string | undefined): Plugin` (`transformIndexHtml` inserts the tags before `</head>`).
- `SITE_DESCRIPTION` = "Serverless financial audit workspace: spreadsheet anomaly detection, Benford analysis and AI-assisted transaction risk review. Try the one-click demo."

- [x] **Step 1: Write the failing tests** — the cases above (unset → `""`; `"https://x.run.app/"` → `og:url` `https://x.run.app/` and `og:image` `https://x.run.app/og-image.png`; a `"` in the URL is escaped); `index.html` contains `<meta name="description" content="` + `SITE_DESCRIPTION`. cicd test: the web build command passes `--build-arg VITE_SITE_URL="$SITE_URL"` and `env["SITE_URL"] == "${{ vars.SITE_URL }}"`.
- [x] **Step 2: Run, expect FAIL. Commit Red** — `test(web): [P8] require description and open graph tags`
- [x] **Step 3: Implement**; `vite.config.ts` reads `loadEnv(mode, process.cwd(), "VITE_").VITE_SITE_URL`. Dockerfile passes `VITE_SITE_URL` like `VITE_API_BASE_URL` (unset when empty). The image: a Playwright screenshot of the landing page at a 1200×630 viewport (done during Task 8's local run; commit it here or there).
- [x] **Step 4: Verify** — vitest, eslint, tsc, `npm run build` (with and without `VITE_SITE_URL`; inspect `dist/index.html`), backend cicd tests.
- [x] **Step 5: Commit Green** — `feat(web): [P8] add description and open graph tags`

### Task 8: [P5] Playwright E2E suite and CI job

**Files:**
- Create: `frontend/playwright.config.ts`, `frontend/e2e/fixtures.ts`, `frontend/e2e/demo.spec.ts`
- Modify: `frontend/package.json` (`@playwright/test` dev dependency, script `"test:e2e": "playwright test"`), `frontend/tsconfig.json` (`include` adds `e2e`, `playwright.config.ts`), `.github/workflows/ci.yml` (job `e2e`), `.gitignore` (`frontend/test-results/`, `frontend/playwright-report/`)
- Test: `backend/tests/unit/test_cicd_workflows.py`

**Interfaces:**
- Consumes: the nginx image of Task 6 (CSP under test).
- Produces: `fixtures.ts` exports `test` (extends `@playwright/test`'s) that records `console` messages of type `error`, `pageerror` events and `securitypolicyviolation` events (via `page.addInitScript` pushing to `window.__cspViolations`) and fails the test in teardown if any occurred.

- [x] **Step 1: Write the CI structure test** `test_ci_e2e_job_runs_playwright_against_the_built_web_image`: job `e2e` exists; Postgres 16 service on `127.0.0.1:5432:5432`; steps in order: `uv sync --frozen --extra dev`, `alembic upgrade head`, uvicorn started in the background on `--host 127.0.0.1 --port 8000`, `docker build --build-arg VITE_API_BASE_URL=http://127.0.0.1:8000`, `docker run -d -p 5173:8080`, a `curl --retry` wait on both `http://127.0.0.1:8000/api/v1/health` and `http://localhost:5173/`, `npm ci`, `npx playwright install --with-deps chromium`, `npm run test:e2e`. Env has `ENV=local`, `VERTEX_AI_ENABLED=false`, a per-run `JWT_SECRET_KEY`. Existing tests (pinned majors, no `continue-on-error`, read-only permissions) must cover it unchanged.
- [x] **Step 2: Run, expect FAIL. Commit Red** — `test(ci): [P5] require an e2e job`
- [x] **Step 3: Write `demo.spec.ts`** (roles and accessible names only; check names against the running UI):
  1. `/` → click the button named like /Start the 1-click recruiter demo/ → workspace heading visible.
  2. Both sample audits listed; open `Q3_2026_Accounts_Payable_Ledger.xlsx` → severity counts and the Benford chart for `amount_usd` visible.
  3. Open the transaction batches view → open `Q4_2026_Wire_Disbursements_Batch` → risk meter (`role="meter"`) visible.
  4. `page.setViewportSize({ width: 390, height: 844 })` → `document.documentElement.scrollWidth <= 390`.
  5. Click "End demo session" → back on `/`.
  The fixture's teardown makes any console/CSP error a failure (`agy` note 1).
  `playwright.config.ts`: `baseURL` `http://localhost:5173`, Chromium only, `retries: process.env.CI ? 1 : 0`, `reporter: "list"`, no `webServer` (CI and the local run start the servers).
- [x] **Step 4: Implement the `e2e` job** to satisfy the Step 1 test (checkout v5, setup-uv v7 with Python 3.12, setup-node v5 with Node 22).
- [x] **Step 5: Verify locally** — Compose Postgres, `alembic upgrade head`, uvicorn on `127.0.0.1:8000` (`ENV=local`), `docker run -d -p 5173:8080` of the Task 6 image built with `VITE_API_BASE_URL=http://127.0.0.1:8000`, then `npm run test:e2e` → 1 passed, no console error. If a CSP violation appears, fix the policy (not the test) and record why. Then backend cicd tests, eslint, tsc, vitest.
- [x] **Step 6: Commit Green** — `test(e2e): [P5] add a playwright demo journey and run it in ci`

### Task 9: Docs and final gates

**Files:** `CLAUDE.md` (§6 new block "Polish group 1", §8: resolved items removed, `AppError` name, a note for `agy`), `README.md` (E2E command in Quality gates; `TRUSTED_PROXY_HOPS` if configuration is listed).

- [x] **Step 1:** Full gates: backend `pytest -v` (against Compose Postgres), `ruff check .`, `ruff format --check .`, `mypy app tests`; frontend `npm run lint`, `npx tsc --noEmit`, `npx vitest run`, `npm run test:e2e`.
- [x] **Step 2:** Update the docs with the real counts and commits.
- [x] **Step 3: Commit** — `docs: record polish group 1`
- [x] **Step 4:** Whole-branch review (superpowers:requesting-code-review), fix findings, then hand the group 2 command list to the user (incl. the new `SITE_URL` repository variable and the post-deploy spoofed-`X-Forwarded-For` check).
