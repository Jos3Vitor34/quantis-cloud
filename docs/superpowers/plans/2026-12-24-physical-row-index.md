# The row number of the sheet: plan

Design: `docs/superpowers/specs/2026-12-24-physical-row-index-design.md`. Branch:
`fix/physical-row-index`, which starts with the spec commits of `agy`. Done in this session, without
subagents. Each task is a failing test (Red commit), then the code (Green commit).

**Constraints**: expand-only migration; the API's structure does not change; `row_count` and
`missing_ratio` still count non-blank data rows; whole-column and header findings keep a null row;
batches do not change.

## 1. [x] The marker: `models/audit_job.py`, migration `0007_row_index_basis`

- `AuditRowIndexBasis = Literal["DATA_ROW", "PHYSICAL"]`; `row_index_basis`, `String(16)`, not null,
  default `DATA_ROW` in the ORM and in SQL, CHECK `ck_audit_jobs_row_index_basis`.
- Tests: the model; the column after the upgrade; the previous revision still inserts and its rows
  read `DATA_ROW`; the CHECK refuses another value; the downgrade drops only this.

## 2. [x] The export reads either numbering: `statistical_engine._Table`, `excel_exporter.py`

- `_Table.row_numbers: array[int]`, filled by `_collect`.
- `ExportContext.row_index_basis`, required, taken from the job. `_write_data` matches by number or by
  position.
- Tests: one source with blank rows before the header and between the data, exported with each basis:
  the same cells are highlighted. A missing row in the .xlsx counts like a blank one.

## 3. [x] Findings say the sheet row: `statistical_engine.py`, `audit_service._complete`, `demo_seed.py`

Together, because a job must never have one without the other.

- Every finding with a row, the two duplicate texts and both `details` lists.
- `_complete` writes `PHYSICAL`; the samples too, with `SAMPLE_SEED_VERSION = 2` and a new fingerprint.
- Tests: CSV and XLSX with leading and inner blank rows; a CSV field with a line break; header and
  whole-column findings stay null; `row_count` and `missing_ratio` unchanged. The numbers pinned in
  the existing tests go up by one, for their header.
- The export of an uploaded file with blank rows, through the API.

## 4. [x] What describes it

`python -m scripts.sync_openapi_docs`; `UPDATE_RULES_PROSE_FIXTURE=1` for the prose fixture; the
comment in `types/audit.ts`; the docstrings; `CLAUDE.md`.

## Review focus

- No finding is left with a position: search for every `row_index=` in the engine (3).
- The cap on physical rows and the one on data rows still fail at the same row (2).
- An export already cached is served as it is (2).
