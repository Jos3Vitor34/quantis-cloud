# Structured references and Excel error values: plan

Design: `docs/superpowers/specs/2026-12-24-structured-refs-and-excel-errors-design.md`.
Branch: `fix/structured-refs-and-excel-errors`. Done in this session, without subagents. Each task is
a failing test (Red commit), then the code (Green commit).

**Constraints**: no change to the API, its contract, migrations or the interface; anything not
recognised stays CRITICAL; every pattern linear on hostile text; `sample_fingerprint()` unmoved.

## 1. [x] `[` in formulas: `services/file_validator.py`, `tests/unit/test_file_validator.py`

`is_dangerous_xlsx_formula(value: object) -> bool` keeps its signature.

- `\[` leaves `_DANGEROUS_XLSX_FORMULA`. One pattern, `_FORMULA_SPANS`, replaces `_STRING_LITERALS`,
  with the groups `quoted` (`'...'`, `''` doubled), `literal` (`"..."`, `""` doubled) and `table`.
- `_set_aside(text: str, *kinds: str) -> str` puts `""` in place of the spans of those kinds.
- The command-word check reads the text without `literal`. The `[` check reads it without `table`
  and, unless `INDIRECT(` is called, without `literal`.
- `table` is a name plus `[]`, `[Column]`, `[#Item]`, `[@...]` or a list `[[...],[...]:[...]]`; with
  no name, only `[#Item]`, `[@...]` or a list that starts with `[#Item]`. Items: `All`, `Data`,
  `Headers`, `Totals`, `This Row`. In a column `[ ] ' #` need the `'` escape; `@` needs it only as
  the first character. Not after a word character or `. ! ' \`, nor before a word character or
  `. ! '`.

Tests: benign, the forms Excel 16 stored in the measurement and the nameless ones; dangerous, the
links and lookalikes of the design, and `='a"b'!A1+cmd!A0&"x"`; 32,000-character hostile texts in
under a second in all.

## 2. [x] The audit reads those formulas by value: `tests/unit/test_statistical_engine.py`

No new code expected after task 1. A structured column with saved results is NUMERIC, with no
FORMULA_INJECTION; without saved results it is plain text, with no finding; `[1]!Rates[rate]` stays
CRITICAL with a saved result.

## 3. [x] Error values: `services/statistical_engine.py`, both unit test files

- `EXCEL_ERROR_VALUES: frozenset[str]`, the English and Portuguese names of the design, `#N/A`
  included. `_is_missing` accepts them besides `NA_TOKENS`, which stays as it is.
- The row-level MISSING_VALUE finding observes the trimmed error, otherwise `(blank)`.

Tests: each name in a CSV column (NUMERIC, one LOW finding that shows it); an XLSX formula with a
saved error; the planted outliers survive one `#DIV/0!`; `N/A` still reads `(blank)`; text that only
contains an error stays text; the export notes the error on its cell.

## Review focus

Each has its test in the task that owns it. An AI report that quotes `#DIV/0!` needs none: the
numeral guard already exempts 0 to 10.

- A CSV in the Windows encoding, where `Ú` is not UTF-8: `#NÚM!` still counts (3).
- Table headers with a line break, accents, `@` or a double quote (1).
- A column of nothing but errors: `EMPTY`, one finding for the column (3).
- An error in a key column: the row is no partial duplicate of another (3).

## 4. [x] Close

The §5 gates of `CLAUDE.md` for the backend, the measurement run again on the real code, random
formulas with and without a hidden link, and `CLAUDE.md` (§6 row, §8 backlog).
