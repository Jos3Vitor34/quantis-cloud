# google-genai 3: plan

Design: `docs/superpowers/specs/2026-12-24-google-genai-3-design.md`. Branch:
`chore/google-genai-3`. Done in one session, without subagents, with
`superpowers:executing-plans`. Commands run from `backend/` with `..\.venv\Scripts\python.exe -m`.

**Constraints**: `google-genai>=3.12,<4`; `httpx2>=2.0,<3` in production; `httpx>=0.28,<1` only in
`dev`; one HTTP request per permit; no change to prompts, model settings or the API; `specs/` and
`GEMINI.md` belong to `agy`.

## 1. [x] Both advisors on the real SDK: `tests/unit/test_vertex_sdk.py` (new)

Written against 1.75, where it passes: it pins today's behaviour before anything moves.

- Set-up: `google.auth.default` replaced with a fake token, `GOOGLE_VERTEX_BASE_URL` pointing at a
  server on `127.0.0.1`, and the service's own `build_vertex_client`. No `client_factory`. Both
  advisor classes, as in `test_vertex_permit.py`; `sleep` and `jitter` do nothing.
- [x] `test_a_timeout_of_the_sdk_is_retried`: a listening socket that never answers,
  `VERTEX_TIMEOUT_SECONDS=0.2`, `VERTEX_MAX_RETRIES=3`. The permit is asked 3 times and
  `AdvisorUnavailableError` is raised. Count permits, not connections: on a slow runner the timeout
  may come while connecting.
- [x] `test_the_sdk_sends_one_request_per_permit`: an HTTP server that answers 429 or 503 (429 asked for
  by the review of `agy`). 3 permits and 3 requests received.
- [x] Mutation check: with `return False` in the place of the timeout line of `_is_transient`, the
  first test fails with `1 == 3`; with `HttpRetryOptions(attempts=2)` in the client, the second fails
  with `6 == 3`. Undo both.
- [x] `pytest tests/unit/test_vertex_sdk.py -v`: 6 passed. Commit
  `test(ai): run both advisors on the real google-genai client`.

## 2. [x] The upgrade

**Red**

- [x] `test_cicd_workflows.py`: `test_google_genai_stays_on_the_major_whose_timeouts_the_advisors_retry`
  expects `google-genai>=3.12,<4` and the Dependabot rule `[">=4"]`. It also expects `httpx2>=2.0,<3`
  among the production dependencies, and no `httpx` there. New comment: a major can change the HTTP
  client again, as 3 did.
- [x] `test_executive_report_service.py` and `test_batch_anomaly_service.py`: the `timeout` cases raise
  `httpx2.ReadTimeout`; `import httpx2` replaces `import httpx`.
- [x] `test_executive_report_service.py`: `test_a_non_transient_error_is_not_retried` gets a second case,
  `httpx2.ConnectError("refused")`: 1 call, no sleep. It passes before and after the fix.
- [x] `pyproject.toml` (three requirements), `uv lock`, `.github/dependabot.yml` (version and comment).
  The lock diff has only the packages the design lists.
- [x] Update the `.venv`, with `UV_LINK_MODE=copy`:
  `uv pip install --python ..\.venv\Scripts\python.exe "google-genai==3.12.0" "httpx2==2.18.2"`. If
  OneDrive stops it halfway, `CLAUDE.md` §8 has the way out.
- [x] `pytest tests/unit -q`: only the timeout cases fail, among them
  `test_a_timeout_of_the_sdk_is_retried` with `1 == 3`. Commit
  `test(ai): expect the retry of google-genai 3 timeouts`, with the dependency files.

**Green**

- [x] `executive_report_service.py`: `import httpx2` replaces `import httpx`; `_is_transient` returns
  `isinstance(exc, httpx2.TimeoutException)`; the comment above `TRANSIENT_STATUS_CODES` follows.
- [x] All the gates of `CLAUDE.md` §5 for the backend: `pytest -v`, `ruff check .`,
  `ruff format --check .`, `mypy app tests`. Commit
  `feat(ai): move to google-genai 3 and retry its timeouts`.

## 3. [x] What describes it: `CLAUDE.md`

- [x] §3: `httpx2` for `httpx` in the backend line. §6: one row. §8: the backlog item goes; Dependabot
  skips google-genai ≥ 4; one gotcha: the advisors' timeouts are `httpx2`'s, and
  `test_vertex_sdk.py` is what notices when the SDK changes client.
- [x] Commit `docs: sync CLAUDE.md with google-genai 3`.

## 4. [ ] Outside the test suite

- [x] `docker build -t quantis-api .`. Inside the image, as its own user: `import httpx` fails, the
  API starts, and a call with a fake token gets 401 from Google, not a certificate error.
- [x] Review of the whole branch, in the session: no subagents, by the user's choice.
- [ ] **By the user**, because it uses their Google credentials:
  `..\.venv\Scripts\python.exe scripts\vertex_smoke_test.py --project-id quantis-cloud-jvf`. Exit
  status 0 and "All checks passed for 3 batches". It makes 3 paid calls, 9 at most, which the daily
  ceiling does not count.
- [ ] Pull request; the four required jobs and `load` pass. Merge only after the smoke test.
- [ ] After the deployment: as a demo visitor, one report and one batch come back with
  `is_fallback=false`. They count towards the 15 attempts of the day.

## Review focus

- An `import httpx` left in `app/` passes the tests, where `dev` installs it, and stops the image from
  starting (2 and 4).
- A timeout while connecting is retried like one while reading: both are `httpx2.TimeoutException`
  (1).
- A refused connection is still not retried, as today: `httpx2.ConnectError` is not a timeout (2).
- The silent server does not slow the suite down: under 1 s per advisor (1).
