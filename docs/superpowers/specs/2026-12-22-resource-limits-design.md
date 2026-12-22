# Resource limits and input hardening — design

**Date**: 2026-12-22 · **Type**: user-directed (security and performance audit; no `tasks.md`)

## Problem

The audit measured the API in a container of the production size (1 GiB, 1 CPU). Memory use was
not bounded by the documented upload caps in two places, some malformed values reached PostgreSQL
and came back as a plain-text 500, two locked packages had published fixes, and the web image
served its bundle uncompressed.

Constitution V already asks for this: "strict file size and row count limits MUST be enforced to
prevent Out-of-Memory (OOM) Denial-of-Service on Cloud Run".

## Decisions

### 1. Every request body is bounded before it is parsed (`core/body_guard.py`)

FastAPI reads and parses a body before any dependency runs, so a rate limit or a 401 comes too
late to save memory. `RequestBodyGuard` replaces `UploadBodySizeGuard` and covers every route:

| Route | Largest body | "Large" from | Large bodies at once |
| :--- | :--- | :--- | :--- |
| `POST /api/v1/audits` | standard upload cap + 64 KiB (unchanged) | 1 MiB | 3 |
| `POST /api/v1/batches` | 5 MiB (1,000 transactions at every field's maximum, in 4-byte UTF-8) | 256 KiB | 1 |
| anything else | 16 KiB | – | – |

- Too big: `413` in the `ErrorResponse` envelope (`AUDIT_FILE_TOO_LARGE` for uploads as before,
  `VALIDATION_ERROR` elsewhere, as for the framework's own 400/404/405).
- A **large** body is read only for a caller with a valid access token (else the usual `401`), and
  only while a slot is free (else `429` with `Retry-After: 5`, the route's existing code). Ordinary
  requests never meet either rule: a 1,000-line batch is about 165 KB.
- A body refused with a 401 or 429 is read to its end and dropped, so a client that is still
  sending gets the answer (and can renew its token) instead of a network error.
- Slots are per instance and are given back when the request ends, however it ends.
- A batch object with more than 50 keys is one validation error: reported one by one, unknown keys
  cost about 1 KB each.

### 2. A workbook may keep only a bounded amount in memory (`services/workbook_guard.py`)

openpyxl's read-only mode streams rows but keeps the workbook-level parts (strings, styles, names,
links) and whatever sits outside the rows, and it loaded all of them twice when a workbook had
formulas. `LedgerWorkbook` reads only what an audit uses (sheet list, date formats, shared strings,
rows), once for the formula view and the saved-result view together. Every part goes through a
second expat parser that sees the same bytes first and stops at these limits:

| Limit | Value | Why |
| :--- | :--- | :--- |
| XML nodes (elements + attributes) kept outside rows | 400,000 | about 600 B each at worst |
| nodes in one row or one shared string | 200,000 | a full 16,384-column row needs about 100,000 |
| bytes in one row or string, or outside them in a part | 16 MiB | |
| distinct element and attribute names in a part | 5,000 | the parser keeps every name |
| text kept (shared strings, inline text, formula text) | 192 MiB | measured as Python stores it |
| text shown, a string counted for each cell showing it | 256 M characters | CPU: about 100 s at worst |
| shared-formula text: one / all | 8,192 / 1,048,576 characters | Excel's formula limit; about 65 B kept per character |
| rows read from all sheets, gaps included | 1,048,576 | Excel's own limit for one sheet |
| document type declaration | refused | OOXML forbids it |

- Cells that show the same text share one copy of it: a long string starting with `=` or a space
  used to be copied for every cell that showed it.
- A worksheet part listed several times is read once.
- A workbook past a limit ends as a `FAILED` job with a message that says what to do. The upload
  route, the contract and the documented row, column and size caps do not change.
- Formatting that openpyxl refuses (an empty `<fill/>`, for one) no longer makes a workbook
  unreadable, since the audit reads nothing but the date formats.

### 3. Values PostgreSQL cannot store are a 422, not a 500

A NUL character is refused in the sign-in e-mail, `key_columns` and every text field of a batch. A report `offset` past the last finding returns an empty page
without querying for it, whatever its size.

### 4. Dependencies and delivery

`dnspython` and `opentelemetry-api` move to their fixed versions, as do two development-only npm
packages. nginx compresses text assets (`gzip_proxied any`, since Cloud Run's front end adds
`Via`).

## Approaches considered

- **Memory-capped child process per audit**: one rule for every shape of file, but it depends on
  `setrlimit` support in the Cloud Run sandbox, does not exist on the Windows dev host, and costs a
  second interpreter in a 1 GiB instance.
- **Smaller archive caps only**: simple, but a cap low enough to be safe refuses real ledgers.
- **Structural limits (chosen)**: deterministic, testable on every platform, and invisible to real
  workbooks.

## Left out, for `agy`

- `specs/openapi.yaml` does not list `413` for `POST /batches` or the `/auth` routes.
- OIDC certificate refetching: 006 AC-3.2 requires a fresh fetch after every refusal on cached
  certificates. Bounding that rate needs an amended AC, so it is not in this change.
- The low-severity items of the audit (list pagination, public `/docs`, overflow of extreme
  amounts, API security headers).

## Verification

Unit and integration tests for each rule (boundary values on both sides, each limit
mutation-checked), the full suites and the e2e tour. Old and new XLSX readers gave identical
results on three generated ledgers, in about the same time. Peak memory in a 1 GiB / 1 CPU
container (128 MiB idle), before and after:

| Request | Before | After |
| :--- | :--- | :--- |
| 31 MiB JSON to `/auth/login`, no sign-in | killed (two at once) | 413, 128 MiB |
| 0.6 MiB workbook, 245 MiB of shared strings | killed | FAILED with the message, 189 MiB |
| 4 MiB batch of unknown keys, three at once | not measured | one 422, two 429, 189 MiB |
| 99,000 × 100 numeric workbook (within the caps) | not measured | COMPLETED in 39 s, 768 MiB |
| the same, with 5 MiB batches sent throughout | not measured | COMPLETED, 899 MiB |
| bundle served to a browser | 383 KB | 114 KB |
