# The row number of the sheet: design

**Date**: 2026-12-24 · **Type**: user-directed, item C3 of the `GEMINI.md` §6 backlog ·
**Status**: decided by `agy` on 2026-12-24 in `specs/domain.md` §2.3, §2.4 and §2.6

## Problem

A finding says "row 5" for what Excel shows as row 6 or more: `row_index` counts data rows from 1,
without the header and without blank rows. The user has to do the sum, and with blank rows in the
file there is no fixed difference to add.

## Decision

`Anomaly.row_index` becomes the row number the user sees in Excel. The rules are in the spec; this
is how the code follows them.

- **Engine.** `_collect` already counts every row it reads, header and blank ones included, and
  `LedgerWorkbook.rows` gives an empty row for each one the .xlsx leaves out. The table keeps that
  number for each data row (`_Table.row_numbers`, an `array`, 0.4 MB at 100,000 rows). The analysis
  still works by position; the number replaces it only in what a finding says: `row_index`, "Same
  values as row N", "first seen at row N", `first_row_index` and `duplicate_row_indices`.
- **Jobs.** `audit_jobs.row_index_basis` says which numbering a job has: `DATA_ROW`, the default, or
  `PHYSICAL`. Migration `0007` adds it. Only the worker's `_complete`, in the same `UPDATE` that
  completes the job, and `demo_seed.py` write `PHYSICAL`. It never leaves the server.
- **Export.** The data sheet leaves the blank rows out, so its rows are matched by number for
  `PHYSICAL` jobs and by position for `DATA_ROW` ones.
- **Samples.** Their numbers change, so `SAMPLE_SEED_VERSION` of the audits goes to 2. The batches
  keep version 1: their `row_index` is the position in the submitted list and does not change.
- **Reports.** No code: the prompt, the numeral guard and the exposure read `row_index` as it is
  stored, so a job is consistent with itself in either numbering.
- **Interface.** No code either: the table shows `row_index`. Only a comment in `types/audit.ts`.

## Approaches

| Approach | Trade-off |
| :--- | :--- |
| **Redefine `row_index`, with a marker on the job** (chosen by `agy`) | One number everywhere. Needs the marker while old jobs exist, at most 30 days. |
| A second field with the sheet row | Keeps old jobs as they are, but the texts and the table would show two numberings. |
| Add the header to the number on screen | No migration, but wrong as soon as the file has a blank row. |

## Accepted

- Jobs from before this change keep the old numbers until retention deletes them.
- After a rollback, the older revision puts the highlights of a `PHYSICAL` job on the wrong rows in
  exports it builds meanwhile (`domain.md` §2.3).

## Left to `agy`

`specs/003-*/data-model.md` (line 57) and `specs/003-*/research.md` (line 72) still describe the
data-row number.
