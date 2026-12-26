# Brazilian ledgers: plan

Design: `docs/superpowers/specs/2026-12-24-brazilian-ledgers-design.md`. Branch:
`feat/brazilian-numbers-and-ai-language`; this plan runs before `2026-12-24-ai-language.md`. Same
session, no subagents, with `superpowers:executing-plans`. Commands run from `backend/` with
`..\.venv\Scripts\python.exe -m`.

**Constraints**: no change to the API, the database or `frontend/`; English files give the same
audit, except where `account` was the only key; the demo samples keep their fingerprint (`test_demo_seed.py` unchanged); `specs/` and
`GEMINI.md` belong to `agy`. Red and Green are separate commits.

## 0. [x] By `agy`: the amendments listed in the design, under "Specs"

## 1. [x] The number format: `statistical_engine.py`, `file_validator.py`

Interfaces:

- `DecimalMark = Literal[".", ","]`; `_parse_number(text: str, mark: DecimalMark = ".") -> float | None`
  and `_to_number(cell: object, mark: DecimalMark = ".") -> float | None`. The default keeps
  `executive_report_service._finding_amount` as it is.
- `_decimal_marks(table: _Table) -> list[DecimalMark]`, one per column, called once by
  `audit_spreadsheet`; `_build_column` and `_infer_type` receive the mark of their column. It stops
  reading a column at the first cell that fits neither format.

**Red**, in `test_statistical_engine.py` and `test_file_validator.py`:

- [x] `test_a_number_is_read_in_the_format_of_its_column`, parametrized on the column's cells and the
  values expected: `1.245,80 / 99,90` → 1245.8, 99.9; `1.234.567 / 500` → 1234567, 500;
  `0,123` → 0.123; `R$ 1.245,80 / -R$ 3,00` → 1245.8, -3; `(1.245,80) / R$ -` → -1245.8, 0;
  `R$ -1.245,80` → -1245.8; `$-1,200.00` → -1200; `12,5% / 3%` → 0.125, 0.03; `R$` + U+00A0 + `1.245,80` → 1245.8; `1,234.56 / 12.5` as today.
- [x] `test_a_column_that_mixes_the_two_formats_is_text`: `1.245,80` with `1,245.80`.
- [x] `test_text_that_only_looks_like_a_number_stays_text`: `10.0.0.1`, `31.12.2026`,
  `123.456.789-01`, `1.2.3`, `-R$-1`, `(R$ -1,00)`.
- [x] `test_the_rest_of_the_file_settles_an_ambiguous_column`: `1.500` is 1500 beside `10,50`, 1.5
  beside `10.50`, 1.5 beside both, 1.5 alone. And the same for a text column of an .xlsx.
- [x] `test_a_signed_brazilian_number_is_not_a_formula`: `-1.245,80`, `- 1.245,80`, `-R$ 1.245,80`,
  `+12,5%`. Still formulas: `-1.245,80+A1`, `-1,2,3`, `-R$A1`, `-R$-1`, `+R$`,
  `=1.245,80`.
- [x] `test_a_ledger_gives_the_same_findings_in_both_formats`: `demo_ledger_anomalies.csv` and its
  rewriting (`;`, comma) give the same count per type, 12 in all, and the same exposure.
- [x] They fail on the values, not on errors. Commit
  `test(audits): expect decimal commas to be read as numbers`.

**Green**

- [x] Implement; `pytest tests/unit -q` passes. Commit
  `feat(audits): read each column in its own number format`.

## 2. [x] The header words: `statistical_engine.py`, `executive_report_service.py`

Interfaces: `_header_tokens` removes accents (`unicodedata`, NFKD). New `PARTY_TOKENS`,
which `account` joins and `IDENTIFIER_TOKENS` loses, and `PORTUGUESE_MONETARY_TOKENS`, a part of
`MONETARY_TOKENS`. `_is_inferred_key` reads `IDENTIFIER_TOKENS | PARTY_TOKENS`, and `_benford_ineligible`
reads `IDENTIFIER_TOKENS | PARTY_TOKENS | TEMPORAL_TOKENS`. `_resolve_key_columns` drops the inferred keys
when all of them are party columns; keys the caller names are never dropped. `_CURRENCY_SYMBOLS` gets
`("$", "USD")` last: `$` is in `r$` too, and it covers `us$`.

**Red**

- [x] `test_a_portuguese_header_is_a_money_column`: valor, `Valor (R$)`, `preço_unitário`, saldo,
  `valor_nota`, `Valor Líquido`; not `centro_custo`, `data_pagamento`, quantidade, `número NF`,
  `taxa_juros`, `percentual_desconto`. `alíquota_imposto` waits: `aliquota` is not in §2.4 yet.
- [x] `test_a_party_column_is_a_key_only_beside_a_document`: `conta` alone, `número da conta` alone,
  `CNPJ` alone, `account` alone, `account_id` alone → no key; `número NF` + `CNPJ` → both;
  `key_columns=["conta"]` → used. The test with `Txn Ref` and `Account-No` stays as it is.
- [x] `test_portuguese_identifiers_and_dates_are_not_benford_tested`: conta, cnpj, documento, ano. The
  existing cases `Account No` and `account_balance` stay as they are.
- [x] `test_a_portuguese_money_column_is_in_reais`: valor → BRL, `valor_eur` → EUR, `valor (US$)` and
  `total` → USD.
- [x] The ledger of task 1 with Portuguese headers: the same 12 findings, exposure 284,250.00 BRL.
- [x] Commit `test(audits): expect Portuguese headers to be recognised`.

**Green**

- [x] Implement; `pytest tests/unit -q` passes, `test_demo_seed.py` without a new fingerprint.
  Commit `feat(audits): recognise Portuguese headers and reais`.

## 3. [x] The guard and the prompt: `executive_report_service.py`

- [x] **Red**: `test_a_figure_in_the_other_format_is_refused` for reports and batches: `9.999.999,99`,
  `1.245,80`, `45,5%`, `1.234.567`. Still accepted: `1, 2 and 3`, `3.1.4`, `INV-20419`.
- [x] **Red**: `test_the_prompt_shows_the_number_the_engine_read`: an outlier observed as `1.245,80` is
  `1245.8` in `top_findings`; one observed as `1,245.80` is unchanged.
- [x] **Red**: `test_the_guard_accepts_only_the_figures_of_the_prompt`: with that finding, prose that says
  `1.245` or `80` is refused and `1,245.80` passes. Commit
  `test(ai): refuse figures the numeral guard cannot read`.
- [x] **Green**: in `_prose_figures`, which both guards call, and `_prompt_observed_value`, which
  `_ground_truth_values` now reads for every finding, the withheld payloads included. Commit
  `fix(ai): refuse figures written in the other number format`.

## 4. [x] What describes it

- [x] `README.md` and `README.pt-BR.md`: out of the roadmap, into what an audit reads. `CLAUDE.md`: §6
  one row; §8 the backlog item goes; one gotcha: read a cell with the mark of its column.
- [x] All the backend gates of `CLAUDE.md` §5, then the load run: 0 ceilings passed.
- [x] After the deployment: upload the Brazilian ledger as a demo visitor, 12 findings.
  - 2026-12-24, PR #68: 12 findings, exposure of R$ 284,250.00.

## Review focus

- An English ledger with one odd column (`1.2.3`, `45,5`): no other column may change its format.
- A column with 99,999 Brazilian amounts and one `n/d`: text, as an English one would be.
- A payload dressed as a number (`-1.245,80|cmd`): CRITICAL.
- `1,234` in a `;` file with decimal commas elsewhere: 1.234, by the rule of the file.
- A 100,000-row file with 50 text columns: the new pass must cost next to nothing.
