# A storage failure says so: plan

Design: `docs/superpowers/specs/2026-12-26-storage-unavailable-design.md`. Branch:
`fix/storage-unavailable`. Same session, no subagents, with `superpowers:executing-plans`.

**Constraints**: the contract is the one `agy` committed (`9877cd2`), 20 codes; `STORAGE_UNAVAILABLE`
comes right before `VALIDATION_ERROR`; the `detail` is "File storage is temporarily unavailable. Please
try again in a moment." and never names a key or a bucket; no `Retry-After`; no migration. Red and Green
are separate commits.

## 0. [x] By `agy`: the amendments listed in the design, under "Specs"

## 1. [x] The providers keep their rule: `storage_service.py`

Interfaces: `_SEND_TIMEOUT_SECONDS = 30`, `_ANSWER_TIMEOUT_SECONDS = 10` and
`_RETRY = DEFAULT_RETRY.with_timeout(20)`, passed to the four client calls and read when they run, so
that a test can shorten them; `_SIGNING_TIMEOUT_SECONDS = 30` around the signature. (The review found
that one limit of 10 s cut slow uploads, and that signing ignored it.)

- [x] **Red**, `tests/unit/test_gcs_failures.py` (new): the real `google.cloud.storage.Client` against
  a local HTTP server, as `test_vertex_sdk.py` does for the model. For save (small, and over the 8 MB
  that make it resumable), read, delete and sign, with a server that answers 503, answers 403, never
  answers, or is not there: `OSError`, never `FileNotFoundError`. A 404 is `FileNotFoundError` for a
  read and a signature, nothing for a delete, and a plain `OSError` for a save (the bucket is gone).
- [x] **Red**: `_delete_files` tries the three keys when each one fails.
- [x] **Red**: the limits reach the client, and a signature that never comes ends.
- [x] **Green**. Commit `fix(storage): report every GCS failure as OSError, within 30 s`.

## 2. [x] The code and the contract

- [x] The Red is already there: the contract tests fail since `9877cd2`. Update the counts they pin (20
  canonical, 19 in 004 and 005) and let the replaced 004 export ignore the new 503.
- [x] **Red**: exactly `createAuditJob`, `createTransactionBatchEvaluation` and `exportAuditWorkbook`
  document a 503, without headers.
- [x] **Green**: `ErrorCode.STORAGE_UNAVAILABLE`, the 503 in the `responses` of the three routes, and
  `python -m scripts.sync_openapi_docs`. Commit `feat(api): document 503 STORAGE_UNAVAILABLE`.

## 3. [x] Uploads and queued batches: `audit_service.py`, `batch_anomaly_service.py`

Interfaces, in `storage_service.py`: `storage_unavailable(key: str) -> AppError`, called while handling
the `OSError`: logs it with its traceback and returns the 503. `discard(storage, key) -> None`: deletes
an object nobody refers to; a failure is logged, never raised.

- [x] **Red**, integration: a storage that fails on save gives 503 with the exact body and the
  `Access-Control-Allow-Origin` header, no row in the database, and one ERROR line with the traceback.
  The same batch with `sync=true` is a 201.
- [x] **Red**, unit: the commit fails and so does the deletion: the commit's error comes out, the other
  is in the log. For both services.
- [x] **Green**. Commit `feat(api): answer 503 when an upload or a batch cannot be stored`.

## 4. [x] The export: `excel_exporter.py`

- [x] **Red**, integration, one test per line:
  - a cached workbook that cannot be signed is delivered as bytes, equal to the cached ones;
  - neither signed nor read: 503;
  - a source that cannot be read: 503, `export_storage_key` stays NULL, and the next export, with the
    storage back, has its data sheet;
  - a sample does not read the storage for its source.
- [x] **Green**: `_stored_export` and `_source_bytes`. Commit
  `feat(export): answer 503 when the storage cannot be read`.

## 5. [x] The page

- [x] **Red**: the lists of codes in `types.test.ts`, `authApi.test.ts` and `describeErrorPtBR.test.ts`;
  the text of a failed upload on the page, in both languages.
- [x] **Green**: `types/auth.ts`, `KNOWN_ERROR_CODES`, `ptBR.ts`. Commit
  `feat(web): say that the file storage is unavailable`.

## 6. [x] What describes it

- [x] `CLAUDE.md`: §2 the counts, §6 one row, §7 the rule, §8 the backlog item goes and one gotcha. The
  READMEs, if they count the codes.
- [x] All the gates of `CLAUDE.md` §5 and the e2e flow; the load run, because the storage is on its path.
- [x] Review of the whole branch, in the session.
- [x] After the deployment: an upload, a queued batch and an export in production still work. A real
  outage cannot be provoked there. (PR #70, checked on 2026-12-26, with the export new and cached.)

## Review focus

- A failure that passes for a missing file: a workbook without its data sheet, cached for good.
- A 503 whose log line or body names the bucket or a credential.
- A slow but working transfer of 25 MB cut by the new limits.
- An `OSError` that is not about storage answered as 503.
- A request cancelled while the file is being saved: no row, and no error hidden.
