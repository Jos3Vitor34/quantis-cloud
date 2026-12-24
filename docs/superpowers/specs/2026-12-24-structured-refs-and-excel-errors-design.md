# Structured references and Excel error values: design

**Date**: 2026-12-24 · **Type**: user-directed, items C1 and C2 of the `GEMINI.md` §6 backlog ·
**Status**: approved on 2026-12-24, with the review of `agy`

Backend only: no change to the API, its contract, the database or the interface.

## What was measured

The three sample files hold neither case, and their audits stay identical. So the Q3 ledger (362
rows) was turned into a real Table and saved by Excel 16, once with two computed columns and once
with five error cells in `amount_usd`. The rules below ran as a throwaway prototype.

| Ledger | | Today | With this change |
| :--- | :--- | ---: | ---: |
| Two structured columns | CRITICAL findings | 725 (724 false) | 1 |
| | Columns analysed as numbers | 1 | 3 |
| Five Excel errors in the amount | Outliers found | 0 | the 2 planted |
| | Benford's Law on the amount | not run | run (357 values) |
| | Financial exposure | none | $283,900.00 |

A single `#DIV/0!` is enough to lose the amount column. Two structured columns over 500 rows would
fill the 1,000 findings kept with false alarms and push the real ones out.

## 1. Structured references

**Problem.** Any `[` counts as a link to another workbook.

**Decision.** Set aside each well-formed structured reference (`Table1[Amount]`,
`Table1[[#This Row],[Amount]]`, `Table1[[Jan]:[Feb]]`, escapes such as `Net '[USD']`), then flag
whatever `[` is left. Anything not recognised stays CRITICAL, so a mistake is a false alarm, never a
missed link. These stay flagged:

- `[1]Sheet1!A1` and `'[1]Q1 Rates'!B2`, the way Excel stores every external link;
- a Table in another workbook: `[1]!Rates[rate]`, `Book.xlsx!Table1[Amount]`;
- a `[` inside a quoted sheet name or path;
- anything shaped like a structured reference right after `!`, or right before `!`, `'` or a name
  (`[@book.xlsx]Sheet1!A1`, `Table1[Amount]!A1`);
- a `[Column]` alone, which reads like the `[1]` of an external link;
- every other rule (DDE, `WEBSERVICE`, URIs, UNC paths). In a CSV every formula stays CRITICAL.

Without a Table name only the forms with `@` or `#` are recognised (`[@Amount]`,
`[[#This Row],[Amount]]`). Excel always stores the name; other programs may not.

**Text in quotes.** `TEXT(A2,"[h]:mm")` and `TEXT(A2,"[$-416]dd/mm/yyyy")` raise the same false
alarm. A `[` inside a string literal is ignored too, unless the formula calls `INDIRECT`
(`_xlfn.INDIRECT` too), the function that turns text into a reference. The other rules still read
the whole formula.

**Quotes are paired by one scanner.** A sheet name may hold a double quote, and today's pattern for
string literals takes it for the start of a text: `='a"b'!A1+cmd!A0&"x"` hides its `cmd!`. The new
scanner reads quoted names, literals and structured references in one linear pass, serves both
checks, and leaves an unclosed quote alone.

## 2. Excel error values

**Problem.** Only `#N/A` counts as missing. Any other error turns a numeric column into text, which
silently drops its statistics, Benford's Law, its outliers and the exposure.

**Decision.** These join the missing-value markers, matched as the whole cell:

- `#NULL!`, `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#NUM!`, `#SPILL!`, `#CALC!`;
- what Excel in Portuguese writes to a CSV: `#N/D`, `#VALOR!`, `#NOME?`, `#NÚM!`, `#NULO!`,
  `#DESPEJAR!`. An .xlsx always stores the English names.

The finding stays `MISSING_VALUE`, LOW. Its observed value is the error itself (`#DIV/0!`, and
`#N/A` too) instead of `(blank)`, so the auditor knows a formula broke. `N/A`, `NULL` and the other
markers still read `(blank)`.

## Approaches considered

- **Set aside what is recognised, flag the rest** (chosen). Small, and it fails safe.
- **Flag only what looks external** (`[1]`, `[book.xlsx]`). Shorter, but a form nobody listed would
  pass as harmless.
- **openpyxl's formula tokenizer.** It reads a structured reference and an external one as the same
  kind of operand, so the rule above would still be needed.
- For errors, **a finding type of its own** would be clearer, but it changes the contract, the
  database CHECK, the interface and the reports.

## Specs

`agy` amended `specs/domain.md` §2.3 item 3 and the 002 `spec.md` and `research.md` §3 on 2026-12-24.

## Limits

- Audits already stored do not change; the file has to be uploaded again.
- A computed column repeats the outliers of the column it comes from, as `=F2/1.1` does today.
- A CSV saved by Excel in Portuguese also writes `1697,18`, which the engine does not read as a
  number (backlog, "decimal-comma CSVs"). There the errors are counted, but the column stays text.

- A column that holds nothing but errors is `EMPTY`, with one finding for the column.
- A Table column with `|` in its name (`Table1[a|b]`) stays CRITICAL, by the DDE rule.

## Verification

Red tests first: the forms Excel wrote, attempts to hide an external link beside or inside a
structured reference, long hostile formulas in linear time, each error value in CSV and XLSX, and the
observed value in the report and in the export. The pinned `sample_fingerprint()` must not move.
