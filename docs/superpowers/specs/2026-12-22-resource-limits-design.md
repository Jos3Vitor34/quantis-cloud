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
| `POST /api/v1/audits` | standard upload cap + 64 KiB (unchanged) | 1 MiB | 4 |
| `POST /api/v1/batches` | 5 MiB (1,000 transactions at every field's maximum, in 4-byte UTF-8) | 128 KiB | 3 |
| anything else | 16 KiB | – | – |

- Too big: `413` in the `ErrorResponse` envelope (`AUDIT_FILE_TOO_LARGE` for uploads as before,
  `VALIDATION_ERROR` elsewhere, as for the framework's own 400/404/405).
- A **large** body is read only for a caller with a valid access token (else the usual `401`), and
  only while a slot is free (else `429` with `Retry-After`, the route's existing code). Ordinary
  requests never meet either rule: a 1,000-line batch is about 150 KB.
- Slots are per instance and are given back when the request ends, however it ends.

### 2. A workbook may keep only a bounded amount in memory (`services/workbook_guard.py`)

openpyxl's read-only mode streams rows but keeps the workbook-level parts (strings, styles, names,
links) and whatever sits outside the rows. The byte cap on the archive does not bound that. All
reads now go through `GuardedArchive`, which follows the same bytes with a second expat parser and
stops the audit once one of these is passed:

| Limit | Value | Why |
| :--- | :--- | :--- |
| XML nodes (elements + attributes) kept outside rows | 400,000 | about 600 B each at worst |
| nodes in one row or one shared string | 200,000 | a full 16,384-column row needs about 100,000 |
| bytes in one row, or outside the rows of a part | 16 MiB | |
| rows in a part | 1,048,576 | Excel's own limit |
| distinct element and attribute names | 5,000 | the parser keeps every name |
| text kept (shared strings, inline text, formula text) | 192 MiB | |
| shared-formula text: one / all / expanded | 8,192 / 262,144 / 200 M characters | Excel's formula limit; CPU |
| document type declaration | refused | OOXML forbids it |

- The shared strings are read by our own loop, which drops each `<si>` as soon as it is read, and
  the formula view and the cached-value view share one list instead of parsing it twice.
- A workbook past a limit ends as a `FAILED` job with a message that says what to do. The upload
  route, the contract and the documented row, column and size caps do not change.

### 3. Values PostgreSQL cannot store are a 422, not a 500

A NUL character is refused in the sign-in e-mail, `key_columns`, and the batch name, transaction
id, timestamp and counterparty. A report `offset` past the last finding returns an empty page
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

Unit and integration tests for each rule (boundary values on both sides), the full suites, and the
audit's own measurements repeated on the 1 GiB container before and after.
