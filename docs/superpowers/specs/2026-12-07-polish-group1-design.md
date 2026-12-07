# Polish, group 1 (code-only items) — design

Date: 2026-12-07 · Branch: `feat/006-polish` · Status: proposed (user-directed; `agy` reviews after the fact)

## Intent

Close the code-only gaps found in the post-005 review so the deployed portfolio demo is secure, observable and
regression-proof. The user authorised behaviour changes outside `specs/`; `agy` reviews the branch afterwards.
`specs/` is not edited (there is no Feature 006 `tasks.md`); a note for `agy` goes in CLAUDE.md §8.

Groups 2 (cloud actions the user runs) and 3 (spec-contradicting behaviour: session on reload, token-family
revocation, Benford header tokens, decimal-comma CSV) are separate designs that follow this one.

## Goals

1. **Client IP for rate limits** cannot be spoofed on Cloud Run.
2. **Security headers**: CSP and HSTS on the web service.
3. **Dependency updates**: Dependabot for uv, npm, GitHub Actions and Docker.
4. **Sweep observability**: the hourly sweep's counts appear in Cloud Logging.
5. **E2E in CI**: a small Playwright Test suite runs against a real stack on every push.
6. **Coverage floor**: CI fails below 93 % backend line coverage.
7. **Naming**: `AuthError` becomes `AppError`.
8. **Link previews**: `meta description` and Open Graph tags.
9. **Fresh demo samples**: seeded samples are replaced when the engine's output for them changes.

## Non-goals / anti-goals

- No API contract change: the OpenAPI document, error codes and response bodies stay byte-identical
  (the contract tests must pass untouched).
- No new runtime cost on the demo path (sample refresh must not run the engine on every cold start).
- No group 2 or group 3 work here.

## Approaches (chosen in conversation)

| Item | Considered | Chosen | Why |
| :--- | :--- | :--- | :--- |
| Client IP | first XFF hop (today) · rightmost hop · trusted hop count | **Trusted hop count from the right**, `TRUSTED_PROXY_HOPS` (default 1) | Cloud Run appends the observed IP on the right; the left is client-controlled. A count survives a future load balancer. |
| CSP delivery | `<meta http-equiv>` in `index.html` · response header | **Header**, `nginx.conf` rendered in the Dockerfile from `VITE_API_BASE_URL` | Headers support `frame-ancestors`; one build argument stays the single source of the API origin. |
| E2E | none (vitest only) · Playwright Test | **Playwright Test** in `frontend/e2e/`, new CI job | Catches integration breaks vitest's mocked fetch cannot. |
| Sample refresh | runtime fingerprint · manual version · CD reseed step | **`SAMPLE_SEED_VERSION` in the sample UUIDs + a pinned-fingerprint test** | Zero runtime cost; CI fails when output changes without a version bump. |

## Design by item

1. **Client IP** (`core/rate_limit.py::resolve_client_ip`): outside `ENV=local`, split `X-Forwarded-For` on commas,
   strip, drop empties, and take the entry `TRUSTED_PROXY_HOPS` from the right (`hops[-n]`). Fewer entries than
   `n` → the socket peer. `TRUSTED_PROXY_HOPS: int = Field(1, ge=1, le=10)` in `Settings` and `.env.example`.
   Local behaviour (ignore the header) is unchanged.
2. **Headers** (`frontend/nginx.conf` → `nginx.conf.template`, rendered by `sed` in the Dockerfile build stage):
   - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;
     font-src 'self'; connect-src 'self' <API origin>; frame-ancestors 'none'; base-uri 'self'; form-action 'self';
     object-src 'none'` (the API origin is `VITE_API_BASE_URL`'s scheme + host; unset → `http://localhost:8000`).
     If the built bundle needs inline styles, `style-src` gains only what a browser check proves necessary.
   - `Strict-Transport-Security: max-age=31536000; includeSubDomains`.
   - Every `add_header` stays `always` and inherited by `/assets/`.
3. **Dependabot** (`.github/dependabot.yml`): weekly; ecosystems `uv` (`/backend`), `npm` (`/frontend`),
   `github-actions` (`/`), `docker` (`/backend`, `/frontend`); minor + patch grouped per ecosystem; majors separate.
   `test_cicd_workflows.py` pins the file's shape.
4. **Sweep log**: `run_maintenance_sweep` logs one INFO record after the last step with the five counters as
   `extra` fields (`event="maintenance_sweep_completed"`) and in the message.
5. **E2E**: `@playwright/test` (dev dependency), `frontend/playwright.config.ts`, `frontend/e2e/*.spec.ts`:
   demo sign-in → both sample audits listed → open the Q3 audit (severity counts, Benford chart) → transaction
   batches → open the wire sample (risk score) → 390 px has no horizontal scroll → sign out. New CI job `e2e`
   (Postgres service, `alembic upgrade head`, uvicorn on `127.0.0.1:8000`, `vite build` + `vite preview` on
   `localhost:5173`, Chromium only). `npm run test:e2e`. Not part of `npx vitest run`.
6. **Coverage**: `[tool.coverage.report] fail_under = 93` in `backend/pyproject.toml` (CI's `pytest --cov=app` then
   fails below it).
7. **Rename**: `AuthError` → `AppError` everywhere in `backend/` (app and tests), no alias.
8. **Link previews**: `<meta name="description">` always. Open Graph / Twitter tags (absolute `og:url`,
   `og:image`) are injected by a small Vite `transformIndexHtml` plugin only when `VITE_SITE_URL` is set; CD
   passes it from a new repository variable `SITE_URL` (the user sets it, group 2). Image:
   `frontend/public/og-image.png` (1200×630, cut from `docs/screenshots/01-login-ledger.png`).
9. **Samples**: `SAMPLE_SEED_VERSION = 1` in `demo_seed.py` and in the batch samples; sample ids become
   `uuid5(NAMESPACE, f"v{VERSION}:{name}")`. `ensure_demo_sample_*` also deletes sample rows (`is_sample` /
   `user_id IS NULL`) whose id is not a current one (cascade removes their anomalies). A unit test pins a SHA-256
   fingerprint of each built sample's persisted payload; a mismatch fails with "bump SAMPLE_SEED_VERSION".
   Changing the ids once (v1) replaces today's rows on the next demo read.

## `agy`'s approval notes (2026-12-07, approved before implementation)

1. **CSP and inline styles.** `BenfordChart.tsx` and `BatchAnomalyPanel.tsx` set `style={{ width/left/bottom/height }}`.
   Use `style-src 'self'; style-src-attr 'unsafe-inline'` (style elements stay blocked); the E2E suite fails on any
   console or CSP error while both panels are open.
2. **Rendering the template.** The Dockerfile extracts strictly `scheme://host[:port]` (no path, no trailing slash)
   and `sed` uses `|` as its delimiter.
3. **Sample fast path.** The DELETE of stale sample rows runs only in the slow path (after the
   `present == len(ids)` early return), in the same transaction as the inserts, so a demo read never writes.
4. **E2E job.** Reuse the Node 24 action majors `test_cicd_workflows.py` pins (checkout v5, setup-node v5,
   setup-uv v7) and read-only permissions; the frontend runs on `http://localhost:5173` (CORS), the backend and
   Postgres on `127.0.0.1`.
5. **Dependabot minutes.** `open-pull-requests-limit: 5` per ecosystem.

At the end of the branch, `agy` does the final sign-off and syncs `GEMINI.md`.

## Constraints

TDD per CLAUDE.md §4 (Red commit, then Green), atomic commits with the item named in the scope
(`fix(rate-limit): [P1] ...`), §5 gates before each commit, `127.0.0.1` for local services.

## Left to the builder

Commit order, test names, the exact Playwright selectors (accessibility-tree roles), and splitting a Red/Green pair
where an item is configuration only (Dependabot, coverage floor, rename: verified by gates, no Red).
