# README reshape and OpenAPI field descriptions: design

**Date**: 2026-12-23 · **Type**: user-directed polish (no `tasks.md`)

## Problem

The README was accurate but long, and had no trade-offs or roadmap section. Its Docker-only path was
broken: the API image does not run migrations, so after `docker compose up` the demo sign-in returned
500. It also listed pandas, which no module imports, and stopped at migration `0004`.

In `specs/openapi.yaml` all 19 operations are described, but most response fields are not.

## Decision

1. **README, both languages**, in the user's order: header and badges, problem and solution,
   architecture and data flow (with a reason per technology), decisions and trade-offs, quickstart,
   tests and CI/CD, roadmap. The GIF, screenshots and diagrams stay. The Python and coverage badges
   read `backend/pyproject.toml` on `main`, so they need no service and cannot go stale; the coverage
   badge shows the floor CI enforces, not the measured value.
2. **OpenAPI**, in its own pull request: a description for every field and parameter, written only
   in the contract. A script copies them to a JSON file that the app adds to `/openapi.json`. `specs/` belongs to `agy`, so that pull
   request is a proposal and waits for their approval. Prose only: no type, name or constraint changes.

## Not chosen

- **The extra audit module.** Prototyped on the demo samples on 2026-12-23:

  | Rule | Result | Outcome |
  | :--- | :--- | :--- |
  | Benford on the first two digits | Q3 ledger: 115 amounts start with 46 to 49, 13 expected | Roadmap |
  | Largest vs. second-largest amount per vendor | The two planted outliers share a vendor and hide each other (ratio 1.95); on clean simulated ledgers of 360 rows, 6 of 30 vendors pass a ratio of 3 | Dropped |
  | Round amounts | 2 of 362 in the Q3 ledger; batches already have `ROUND_NUMBER_SPIKE` | Dropped |
  | Gaps in invoice numbers | None in the three samples; a filtered export would raise false alarms | Dropped |

- **A coverage service** such as Codecov: one more account and token for one number.
- **Migrations on container start**: two instances could run them at once, and CD already runs them.

## Verification

- The Docker-only steps, run from a fresh clone with an empty database: demo sign-in 200, `/docs` 200,
  app 200, CORS header for `http://localhost:5173`.
- Every relative link and anchor in both files resolves, and both have the same structure.
- Test counts: 2,896 backend tests collected (one runs only on POSIX), 555 frontend tests passed.
