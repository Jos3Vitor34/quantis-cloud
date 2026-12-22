# Load and concurrency tests — plan

**Design**: `docs/superpowers/specs/2026-12-22-load-and-integration-tests-design.md` (approved
2026-12-22). **Rules**: `specs/domain.md` §2.9 item 5, `specs/005-*/spec.md` US1 scenario 8.
**Branch**: `test/load-and-integration`. Executed inline, each step Red, then Green, with the §5
gates of `CLAUDE.md` before every commit.

## Constraints

- No contract, schema or migration change. No new runtime or dev dependency.
- The runner needs only Python 3.12 and Docker, so the CI job installs nothing: the input files are
  generated inside the API image, which has `openpyxl`.
- k6 is `grafana/k6:2.4.0`, PostgreSQL `postgres:16-alpine`.
- k6 reports numbers; `load_report.py` is the only judge. An untouched k6 metric is left out of the
  summary, so the scripts touch every counter once and a missing one fails the run.

## Review focus

1. A k6 script that throws does not fail k6: the exception is counted and fails the run.
2. An iteration cut short by k6 leaves an accepted job unchecked: accepted must equal finished.
3. The API dies in the first phase: the other phases are skipped, the verdict is still written and
   the containers are still removed.
4. The row of a batch that lost its dispatch reply has findings: they are loaded before the reply.
5. A demo user deleted during their audit: no foreign-key error, no file left.

## Tasks

### 1. A real-pool test harness (`tests/conftest.py`, `tests/integration/test_concurrency.py`)

- [ ] Move `CommittedDb` and `committed_db` to `conftest.py`; `test_auth_sessions.py` uses them.
- [ ] `live_app` fixture: the app on `get_engine()` (no `get_db_session` override), engine and
  sessionmaker caches cleared before and after, engine disposed, every table emptied.
- [ ] Cases 1, 2, 3, 6 and 7. They describe today's behaviour, so they pass at once; check each by
  breaking the code it guards (claim without its status filter, sweep without its cutoff, a pool of
  1 with no overflow).

### 2. Audit worker (`services/audit_service.py`)

- [ ] Red: case 4 for audits (worker finishes; worker fails), case 5, case 8 (error and
  cancellation after the commit), and a status that cannot be read keeps the file.
- [ ] Green: `_complete(...) -> bool`, guarded on `PROCESSING` with `RETURNING id` before the
  findings; `_fail(...) -> bool`, guarded the same way; `_may_delete_upload(sessions, job_id) ->
  bool`, true only when the row is `FAILED` or gone.

### 3. Batch worker (`services/batch_anomaly_service.py`)

- [ ] Red: case 4 for batches (finishes; fails), and a demo user deleted during the evaluation.
- [ ] Green: `_complete` and `_fail` guarded on `RUNNING`, findings only after `RETURNING id`.

### 4. Dispatch failures (both services)

- [ ] Red: the worker has claimed or completed the work when the dispatch fails. The stored row and
  file stay, the endpoint answers 202 with the row as it is, and a batch carries its findings.
- [ ] Green: `UPDATE ... WHERE status = 'PENDING'` (`'QUEUED'`) `RETURNING id`; with no row back,
  reload with `populate_existing` (`selectinload(anomalies)` for a batch).

### 5. Input files (`scripts/load_fixtures.py`)

- [ ] `ledger_rows(rows, seed)`, `write_csv`, `write_xlsx`, `batch(rows, seed, padding)`, and a
  `main` that writes the four files and `expected.json` (findings and flagged transactions).
- [ ] Tests: same seed, same content; sizes on the intended side of 1 MiB, 5 MB and 256 KiB; the
  engine and the rules engine return the numbers in `expected.json` (the 100,000-row number is
  checked by the load run itself).

### 6. Limits and verdict (`load/limits.json`, `scripts/load_report.py`)

- [ ] `limits.json`: phase settings read by k6; measures with target, ceiling, phase and minimum
  samples; minimum jobs per phase.
- [ ] `judge(limits, summaries, container) -> Verdict(failures, warnings)` and
  `render(...) -> str` (Markdown).
- [ ] Tests: a clean run passes; one test for each failure in section 3 of the design, for a missing
  counter, a missing phase, an interrupted client and a script error; a missed target only warns.

### 7. The runner (`scripts/load_test.py`)

- [ ] `python -m scripts.load_test --image <image> [--memory 1g] [--phases ...]`. Command builders are
  pure functions; one `docker(...)` helper runs them.
- [ ] Tests without Docker: the API flags, the pinned tag, no published port, the raised budgets and
  only those, cleanup after a failure at any step, exit status 0, 1 or 2.

### 8. The k6 scenarios (`load/lib/client.js`, `steady.js`, `heavy.js`, `saturation.js`)

- [ ] Shared client: classify every response, retry an expected 429, follow a job to its end.
- [ ] Heavy phase: one VU runs the auditor and the pollers on k6's event loop, so the pollers stop
  when the export ends and no idle time dilutes the percentile.
- [ ] Run for real; set the minimum samples and, if needed, the number of users from the results.

### 9. CI (`.github/workflows/ci.yml`, `scripts/load_changes.py`)

- [ ] `load_changes.py`: decide from the event and `git diff HEAD^1 HEAD`; anything but a clear
  "nothing relevant changed" on a pull request means run. Tested on real temporary repositories.
- [ ] The `load` job, pinned by `test_cicd_workflows.py`.

### 10. Proof and documents

- [ ] See each blocking check fail for real; record the results in the design, section 6.
- [ ] Three passes in a row locally; all §5 gates.
- [ ] `README.md`, `README.pt-BR.md`, `CLAUDE.md`. Then, with the user's go-ahead, push, open the
  pull request and see three passes in CI.
