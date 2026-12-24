# AI text in the reader's language: design

**Date**: 2026-12-24 · **Type**: user-directed, "Visitor-locale AI prose" of the `GEMINI.md` §6
backlog · **Status**: approved on 2026-12-24, with the review of `agy`, and built after the spec
amendments · **Branch**: `feat/brazilian-numbers-and-ai-language`, after
`2026-12-24-brazilian-ledgers-design.md`

## The problem

In the Portuguese interface, what the rules engine writes is translated and what the model writes
stays in English: the summary, the patterns and the actions of a report, and the narrative and the
explanations of a batch. The better text is the one the reader may not be able to read.

It is more than a line in the prompt, for two reasons:

- **One report is saved per audit**, and the two samples are shared by every visitor.
- **The numeral guard reads English only.** On Portuguese sentences, today's guard:

| Sentence | What it reads |
| :--- | :--- |
| `R$ 9.999.999,99`, `45,5%`, `R$ 1,2 milhão` | nothing: an invented figure would pass |
| `143.000 dólares` | 143 |
| `R$ 45 mil` | 45 |
| `Nível 2B` | 2 billion |

A prototype with a Portuguese table read 18 such sentences correctly, and refused `US$ 1,245.80`.

## Decision

**1. The client says the language.** `language` is `en` (default) or `pt-BR`, the two of the
interface: a query parameter of `GET /audits/{id}/executive-report`, a field of `POST /batches`. Both
answers get `language`, the one the text is written in. A client that sends nothing sees no change.

**2. One saved report per language.** English stays in `executive_report`; Portuguese gets its own
nullable column. Every rule of §2.5 holds for each language by itself: the cache, `force`, the report
of a sample that stays, and the AI report that a fallback never replaces.

**3. A batch is written once**, in the language of whoever submits it, and stays in it.

**4. The guard reads the language it checks.** One table per language. The Portuguese one:

| | |
| :--- | :--- |
| Numbers | `1.234,56`; one in the format of the other language is refused, thousands included (`10,000`) |
| Magnitudes | mil, milhar, milhão, bilhão, trilhão and their plurals; mi, bi, tri; K, M, MM, B, BN |
| Horizons | dia, semana, mês, hora, minuto and their plurals, `min`, `h`; also a span: `45 a 180 dias`, `5 a 15 dias` |
| Fiscal years | `exercício (fiscal) (de) 2026`, `ano fiscal 2025-2026`, `ano-calendário 2026`, `AF`, `EF`, `FY` |
| Labels | nível, fase, etapa, seção, camada, anexo, apêndice, tier + digit + letter (`Nível 2B`) |
| Identifiers | CNPJ and CPF are not figures |
| Dates | `31/12/2026` is not read, as `2026-12-31` is not today |

A span is a horizon only when each of its numbers is a standard one or 0 to 10, and no currency comes
before it: `777 a 180 dias` is still checked.

Both tables also refuse what they cannot read. Until now the English one passed `9.999.999,99`,
`45,5%` and `$9,9M` without checking them, and read `R$ 10.000` as 10. A figure with three decimals is
checked to the third one. The other tolerances do not change.

**5. The rules engine keeps writing English**, and the interface keeps translating it. So a
deterministic text always has `language: en`. An AI text in Portuguese can still hold sentences of the
engine (a pattern the model left out, the findings after the 15th of a batch): the interface
translates those too when `language` is `pt-BR`.

**6. The interface asks for the language it is in.** Switching language opens the report of that
language, and the first time it is written then. Text in another language than the page is marked with
`lang`, so a screen reader pronounces it right. Only a batch can have such text: a report is always
asked for in the language of the page.

**7. The export stays in English**, as all its labels are. It quotes the English report, or the
deterministic one if no English report exists. A Portuguese report neither enters it nor makes it
stale.

## What it costs

Production allows 15 model attempts a day.

- An audit read in both languages takes two reports instead of one. In one language, nothing changes.
- The two samples need one Portuguese report each, once.
- Past the ceiling the engine writes, and the reader gets that text in Portuguese, as today.

**Measured live** on 2026-12-24, in Portuguese: the guard read 155 figures and refused none, and the
largest reply took 3,257 of the 8,192 tokens. That is four replies: a refusal is still possible, costs
an attempt and falls back.

## Approaches considered

| | For | Against |
| :--- | :--- | :--- |
| **A report per language, when first asked** (chosen) | Pays only for what is read; small, separate failures | A second wait of about 11 s, once per audit |
| Both languages in one call | One attempt; switching is instant | Twice the output within the same 35 s and 8,192 tokens, half of it never read; one wrong figure loses both |
| Translate the saved English report | One source of truth | Another model call, and the guard has to run again anyway |
| Only new reports, in the language of the first reader | No new column | The first visitor would choose the language of the samples for everybody |

## Specs: for `agy`, before the code (Principle IV)

- **`specs/openapi.yaml`** and the feature copies: the parameter and the field of the requests;
  `language` in `ExecutiveReportResponse`, `TransactionBatchEvaluationResponse` and
  `TransactionBatchEvaluationSummaryResponse`; "Plain-English" goes from the descriptions. Still 21
  operations and 19 error codes; a language outside the two is `VALIDATION_ERROR`.
- **`specs/domain.md`**: §2.3 and §2.7, the two columns below; §2.5, decisions 2, 4, 5 and 7; §2.7 and
  §2.8, decision 3. FR-012 of 002 and FR-009 of 003 ask for user-facing text in English: an exception
  for this prose.
- **The prompts**, in the plans of 003 and 004. The English ones stay as they are, byte for byte.
  Proposal for Portuguese: "100% English" and "plain-English" become Brazilian Portuguese, and one rule
  is added:
  > Write numbers the Brazilian way (`1.234,56`, `45,5%`, `R$ 1,2 milhão`), converted from the JSON,
  > which uses `1234.56`. Keep column names, transaction ids, category names and `audit_flags` exactly
  > as they are given or in English upper snake case.
- **The table of decision 4.**

**Migration `0008`**, expand-only: `audit_jobs.executive_report_pt_br` (JSONB, NULL) and
`transaction_batch_evaluations.language` (VARCHAR(8), NOT NULL, default `en`, CHECK).

## Limits

- Batches and reports already saved stay in English. For a report, the Portuguese one is written the
  first time it is asked for.
- Numbers written out in words are not checked, in either language, as today.
- The flags the model adds to a finding stay in English.
