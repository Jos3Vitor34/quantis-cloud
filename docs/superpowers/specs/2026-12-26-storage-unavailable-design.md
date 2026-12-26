# A storage failure says so: 503 `STORAGE_UNAVAILABLE` — design

**Date**: 2026-12-26 · **Type**: user-directed, from the backlog ("storage `OSError` → `AppError`").
The user and `agy` chose approach 1 below.

## The problem

When Google Cloud Storage does not answer, or the local disk is full, an upload or a queued batch ends
in Starlette's own 500: plain text, outside `ErrorResponse`, and without CORS headers, because it is
written outside `CORSMiddleware`. The browser cannot read it, so the page says "Unable to reach the
server. Check your connection" and blames the visitor's network.

Measured on 2026-12-26, with the real storage client against a server that only answers 503:

| Operation | What the client raises | What our code catches |
| :--- | :--- | :--- |
| save | `RetryError` | `GoogleAPICallError`: not this one |
| read, delete | `RetryError` | `NotFound` only |
| sign (`exists`) | `RetryError` | `GoogleAPICallError`, `GoogleAuthError`: not this one |

So the providers break their own rule, "callers handle storage failures as `OSError`", and what depends
on it does not work in a real outage:

- the export does not deliver the workbook it has already built when it cannot cache or sign it;
- the hourly sweep stops at the first file it cannot delete and skips the rest of that hour's work.

The tests do not see it because they raise `ServiceUnavailable` by hand. The client also insists for up
to 120 s, which is as long as the page waits for an upload or an export.

## Decision

**1. The providers keep their rule.** `GCSStorageProvider` raises `FileNotFoundError` for a missing
object and `OSError` for every other failure, in all four operations: `GoogleAPIError` (the parent of
`RetryError` and `GoogleAPICallError`), `GoogleAuthError`, and the client's `InvalidResponse` and
`DataCorruption`. This alone repairs the sweep.

**2. A shorter wait.** 10 s for each answer and no new attempt after 20 s, so an operation gives up
within about 30 s. Connecting and sending the body have 30 s of their own. The first version gave them
the same 10 s, taking them for silence, but the client counts the whole body: measured over TLS, a slow
25 MB upload was cut. Downloads are not affected. The signature has 30 s in all, because the client
calls IAM with 120 s that we cannot change.

**3. The request answers 503.** Where a request cannot go on without the storage, the service logs the
failure with its traceback and raises `AppError(STORAGE_UNAVAILABLE, status_code=503)`, which is
answered inside `CORSMiddleware`. The `detail` is fixed and names no key or bucket: "File storage is
temporarily unavailable. Please try again in a moment." No `Retry-After`: nobody knows when it returns.

| Request | The storage fails on | Answer |
| :--- | :--- | :--- |
| `POST /audits` | saving the upload | 503, and no job is created |
| `POST /batches`, `sync=false` | saving the payload | 503, and no batch is created |
| `POST /batches`, `sync=true` | (does not use it) | unchanged |
| `GET /audits/{id}/export` | signing a cached workbook | its bytes, through the API |
| | reading those bytes too | 503 |
| | reading the source spreadsheet | 503 |
| | saving or signing a new workbook | its bytes, as designed in feature 003 |

- **An unreadable source is never treated as a missing one.** A missing source gives a workbook without
  its data sheet, which would then be cached: a passing failure would spoil the export for good.
- **Samples do not read the storage for their source**: it is never there, so it is rebuilt directly.
  A sample whose workbook is not cached yet can be exported during an outage. Once it is cached, the
  first two lines of the export apply to it as to any other job.
- **Reading a cached workbook when it cannot be signed** is what `ENV=local` always does, so its memory
  is what the load run already measures.

**4. A failed clean-up does not hide the first error.** When the insert of a job or a batch fails, its
file is deleted. If that fails too, it is logged and the database error goes on. The bucket's 30-day
rule removes the file.

**5. The page says it.** `STORAGE_UNAVAILABLE` enters `ErrorCode` in `types/auth.ts`. English shows the
server's `detail`; `ptBR.ts` says "O armazenamento de arquivos está temporariamente indisponível. Tente
novamente em instantes."

## Specs: for `agy`, before the code (Principle IV)

**`specs/openapi.yaml`** and its copies:

- `ErrorResponse.error_code`: `STORAGE_UNAVAILABLE`, right before `VALIDATION_ERROR`. 20 codes.
- A `503` in `createAuditJob`, `createTransactionBatchEvaluation` and `exportAuditWorkbook`, after their
  `429`, with the usual `ErrorResponse` content and no headers. Suggested descriptions:
  - `createAuditJob`: "File storage is temporarily unavailable; no audit job was created
    (`STORAGE_UNAVAILABLE`)."
  - `createTransactionBatchEvaluation`: "File storage is temporarily unavailable; no batch was created
    (`STORAGE_UNAVAILABLE`, `sync=false` only)."
  - `exportAuditWorkbook`: "File storage is temporarily unavailable (`STORAGE_UNAVAILABLE`)."

| File | Code | `503` in |
| :--- | :--- | :--- |
| canonical, 008 (identical), 005 | yes | upload, batch, export |
| 004 | yes | upload, batch |
| 003, 002 | yes | upload |
| 001 | no | none |

The exports of 003 and 004 are the ones that feature 005 replaced, and stay as they are. The internal
worker and sweep routes do not change: they record or log a storage failure and never answer 503 for it.

**`specs/domain.md`**:

- §2.3 (`AuditJob`) and the batch invariants of §2.8: a file that cannot be stored is `503`
  `STORAGE_UNAVAILABLE`, and nothing is persisted.
- §2.6, item 3: a workbook that cannot be signed is delivered as `200 OK` binary in production too
  (already true for a new one); a storage that cannot be read is `503`, and a workbook is never built or
  cached without a source that exists but could not be read.
- §2.9: a file that cannot be deleted never stops the sweep.

## Approaches considered

| | For | Against |
| :--- | :--- | :--- |
| **1. A 503 for storage** (chosen) | The right message, on the three routes that need it | A new code in the contract |
| 2. Also a code for any unexpected failure | Covers the database being down | The whole API changes, and a catch-all must be placed inside CORS and can hide bugs in tests |
| 3. Only the internal repairs | No contract change | The page keeps blaming the visitor's connection |

How the 503 is raised: at the call sites, as every other `AppError`, rather than by a handler for
`OSError` in `main.py`. The export has to choose between a 503 and the bytes, and a handler would also
answer 503 for an `OSError` that has nothing to do with storage.

## Limits

- A failed upload or batch still counts towards the hourly limit of the address.
- A worker that cannot read its file marks the job FAILED, as today; it is not retried.
- An unreachable database still ends in the plain 500. That is approach 2, a separate piece of work.
- An upload of 25 MB slower than about 0.8 MB/s is cut. Between Cloud Run and a bucket of the same
  region that means a fault. The client's default would cut it at half that speed.
- An export can wait for two operations in a row, for example a signature and then the bytes: about
  60 s, still half of what the page waits.
- A refused upload over 8 MB leaves the address of its upload session in the log, as before. Only the
  project's own accounts read the logs.
- In an outage the sweep waits up to 30 s for each file. It deletes only those of stranded work, a few.

## Verification

- **The real storage client against a local HTTP server** that answers 503, 403 or nothing at all, for
  the four operations: the type of the error and the time it takes. Errors raised by hand are what hid
  this.
- Integration tests of the seven rows of the table, with the CORS header checked on every 503; a source
  that cannot be read leaves nothing cached; the sweep passes a file it cannot delete.
- The insert fails and the clean-up fails: the database error is the one that comes out.
- Contract tests: 20 codes in the canonical file and 19 in the 004 and 005 copies; the test that
  compares the statuses of the replaced 004 export allows the new 503; the parity of the generated
  document. Vitest for the text in both languages. All the gates of `CLAUDE.md` §5.
