# API warm-up on page load — design

**Date**: 2026-12-09 · **Type**: user-directed polish (no `tasks.md`)

## Problem

`quantis-api` runs with `min-instances=0`. On 2026-12-09 the first request after an idle period
took 14.9 s and the next one 0.29 s. A recruiter who opens the site and clicks
**Start the 1-click recruiter demo** pays that whole cold start on the click.

## Decision

When the SPA boots (`main.tsx`), fire one unauthenticated `GET {API_BASE_URL}/api/v1/health` and
ignore its outcome. The API instance (and its Neon connection path) starts while the visitor
reads the landing page, so the demo click usually lands on a warm instance.

- `warmUpApi()` in `frontend/src/services/warmUpApi.ts`: no `Authorization` header, resolves on
  any outcome (non-2xx, network failure), never rejects, so it can never surface as an unhandled
  rejection or a UI error.
- Called once from `main.tsx`, not from `LoginPage`: it runs once per page load (not on every
  re-render or StrictMode double-mount of the page) and stays out of the component tests'
  `fetch` call sequences.
- Tokens live in memory only, so every page load starts signed out: there is no case where the
  warm-up is wasted on an already-warm, signed-in session worth skipping.

## Not chosen

- `min-instances=1`: always-on cost breaks the < $10/month FinOps target (Constitution).
- A "first load may take a few seconds" note: it explains the delay instead of removing it.

## Cost and safety

`/health` is unauthenticated, rate-limit free and touches no database. One extra request per page
load; the CSP's `connect-src` already allows the API origin.

## Verification

- Vitest (`tests/warmUpApi.test.ts`): the request's URL, method and missing auth header; resolves
  on a 503 and on a network failure.
- Playwright (`e2e/demo.spec.ts`): loading `/` sends the `/api/v1/health` request.
