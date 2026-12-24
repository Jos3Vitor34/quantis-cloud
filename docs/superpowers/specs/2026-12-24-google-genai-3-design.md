# google-genai 3: design

**Date**: 2026-12-24 · **Type**: user-directed, item D2 (the `google-genai` 3.x item of the
`GEMINI.md` §6 backlog) · **Status**: approved on 2026-12-24, with the review of `agy`

Backend only: no change to the API, its contract, the database, the prompts or the interface.

## Problem

The API is held on `google-genai` 1.75 (`<2`), two majors behind. Version 3 replaced the SDK's HTTP
client, `httpx`, with `httpx2`, whose errors are other classes. `_is_transient`, which both advisors
use, knows only `httpx.TimeoutException`, so after the upgrade a timeout would go straight to the
deterministic text instead of being tried again.

Nothing would show it: the tests raise the SDK's errors by hand, so they keep raising the old one.

## Measured

On 2026-12-24, with 3.12.0 in a separate environment and both advisors calling a local server
through the real SDK:

| | 1.75.0 | 3.12.0, code as it is |
| :--- | :--- | :--- |
| Attempts when the server never answers | 3 | **1** |
| Attempts on 503 | 3 | 3 |
| HTTP requests per permit of the daily ceiling | 1 | 1 |
| Request path and body, reports and batches | | identical |
| `tests/unit` | | 2,250 pass, so they miss the lost retry |
| `mypy app tests` | | passes |

- **Lock file**: `google-genai` moves, and `httpx2`, `httpcore2`, `truststore` and `httpx2-jsfetch`
  (Emscripten only, never installed here) come in. Nothing else changes.
- **Certificates**: the SDK now trusts the operating system's store instead of `certifi`. From
  `python:3.12-slim`, as a user without privileges, the call reaches Google over TLS (401 for a fake
  token). The image brings `ca-certificates` with 148 authorities.
- **Other breaking changes of 2.0 and 3.0**: the Interactions API, which we do not use, and the
  default version of the Gemini Developer API. Vertex AI clients stay on `v1beta1`.

## Decision

- `google-genai>=3.12,<4`. Dependabot skips 4 and later instead of 2 and later, so minor versions
  come in its monthly group again.
- `_is_transient` retries `httpx2.TimeoutException`. `httpx2>=2.0,<3` becomes a direct dependency,
  because we import it.
- `httpx` moves to the `dev` extra. That import was its only use in the service; the tests still use
  it to call the app.
- **A test of both advisors on the real SDK** (`tests/unit/test_vertex_sdk.py`), with a local server
  in the place of Vertex AI:
  - a server that never answers gets three attempts. This is the test that was missing: it fails
    whatever the next HTTP client is called;
  - a server that answers 429 or 503 gets exactly one request per permit. If a later version retried by
    itself, the daily ceiling would count fewer calls than are made and paid for.

## Approaches

| Approach | Trade-off |
| :--- | :--- |
| **Follow the SDK to `httpx2`** (recommended) | One line of code. The image swaps one HTTP client for another. |
| Version 3 with `google-genai[httpx]` and `GOOGLE_GENAI_HTTP_CLIENT=httpx` | No code change, but the image carries both clients and the retry depends on an environment variable nobody would miss. |
| Accept the timeouts of both clients | Also works with 1.75, which nobody will run again. Keeps `httpx` in the image for a branch that is never taken. |
| Leave the retries to the SDK (`HttpRetryOptions`) | It retries inside one call, without asking for a permit, so the daily ceiling would stop counting retries. |
| Stay on 1.75 | No work now, but fixes only come out for 3.x, and the distance grows. |

## Accepted

- The certificates of the image are checked by hand in this change, not in CI. If they were ever
  missing, reports and batches would fall back to the deterministic text; nothing would stop.
- The live run covers the batch advisor only. Reports use the same client and the same retry, and
  their request did not change. One report is read in production after the deployment.
- Going back is a revert: nothing that is stored depends on the version.

## Out of scope

Moving the tests from `httpx` to `httpx2`, and any new feature of the SDK.

## Left to `agy`

`GEMINI.md` (stack version in §5 and the backlog item in §6) and `specs/004-*/research.md` (line
106) still name `google-genai` 1.x.
