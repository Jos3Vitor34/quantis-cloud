# AI text in the reader's language: plan

Design: `docs/superpowers/specs/2026-12-24-ai-language-design.md`. Branch:
`feat/brazilian-numbers-and-ai-language`, after `2026-12-24-brazilian-ledgers.md`, whose task 3 this
one extends. Same session, no subagents, with `superpowers:executing-plans`.

**Constraints**: a request without `language` gets the same answer as today, plus `language: "en"`; the
English prompts do not change by a byte; one permit per HTTP request; migration `0008` is expand-only;
model text reaches a reader only after the guard of its own language; UI copy only in `en.ts` and
`ptBR.ts`. Red and Green are separate commits.

## 0. [x] By `agy`: the amendments listed in the design, under "Specs"

Tasks 2 to 6 wait for them. Then, from `backend/`: `python -m scripts.sync_openapi_docs`. The parity
tests fail until task 4: that is the Red of the contract.

## 1. [x] The guard, one table per language: `services/prose_guard.py` (new)

The patterns and `_prose_figures` leave `executive_report_service.py`, which both services import from
today, in a commit that changes no behaviour (`refactor(ai): move the numeral guard to its own module`).

Interfaces: `ProseLanguage = Literal["en", "pt-BR"]` in `models/base.py` (the models need it, and they
do not import the schemas);
`prose_figures(text: str, language: ProseLanguage) -> list[ProseFigure]`.

- [x] **Red**, `test_prose_guard.py`: the sentences of the design's table and their values: `143.000` →
  143,000; `R$ 45 mil` → 45,000; `R$ 1,2 milhão` and `R$ 1,2 mi` → 1,200,000; `R$ 3 bilhões`; `45,5%` →
  45.5; `linhas 50 a 100` → 50 and 100. No figure: `em 180 dias`, `em até 15 minutos`, `45 a
  180 dias`, `15 a 30 min`, `5 a 15 dias`, `24 h`, `exercício de 2026`, `exercício fiscal de 2026`,
  `ano-calendário 2026`, `AF 2026`, `Nível 2B`, `Camada 2B`, `31/12/2026`, `INV-20419`. Still read:
  `777 a 180 dias`, `R$ 45 a 180 dias`, `linhas 45 a 180`, `45/13/2026`. Refused: `US$ 1,245.80` in Portuguese, `1.245,80` in English.
- [x] **Red**: `143,000` in Portuguese prose is 143, so it is refused when the audit says 143,000.
- [x] **Green**. Mutation check: with the English table used for `pt-BR`, the tests fail. Commits
  `test(ai): …`, `feat(ai): check the figures of Portuguese prose`.

## 2. [x] Migration `0008_ai_language` and the models

- [x] **Red**: `test_audit_models.py`, `test_models.py`: both columns, the default and the CHECK.
  **Green**: migration and models. `test_migration_safety.py` and the CHECK comparison pass.
- [x] `executive_report_pt_br` is deferred in the mapping itself, not in the lists of `audit_service.py`: so
  the worker and the export do not load it either.

## 3. [x] Reports: `executive_report_service.py`, `schemas/audit.py`

Interfaces: `ExecutiveReportResponse.language: ProseLanguage = "en"` (a report saved before has none);
`get_or_generate_executive_report(..., language: ProseLanguage = "en")`; the column comes from one
table, `audit_service.REPORT_COLUMNS`, used by the read, the second check inside the slot and
`_save_report`.

**Red** (integration, with a fake advisor):

- [x] Each language is generated once and served from its own column; asking for one never returns or
  replaces the other.
- [x] For `pt-BR`: `force` keeps a sample's AI report; a fallback does not replace an AI report; the
  second of two simultaneous requests gets the first's report and its hourly quota back.
- [x] A Portuguese report leaves `export_storage_key` and `executive_report_generated_at` alone, and the
  export quotes the English report, or the deterministic one when there is none.
- [x] A fallback asked for in Portuguese has `language: "en"`.
- [x] The system prompt is `EXECUTIVE_ADVISOR_SYSTEM_PROMPT` for `en` and the text of 003's plan for
  `pt-BR`.

**Green**; commits `test(ai): …`, `feat(ai): write the executive report in the reader's language`.

## 4. [x] Batches and the two endpoints

Interfaces: `TransactionBatchCreateRequest.language = "en"`; `QueuedBatchPayload.language = "en"` (a
payload queued by the previous revision has none); `evaluate_batch(..., language="en")`;
`BatchAssessment.language`, `"en"` for every deterministic assessment.

- [x] **Red**: a `pt-BR` batch, sync and queued, reaches the advisor with the Portuguese prompt, is
  checked by the Portuguese table and is stored with `language="pt-BR"`; its fallback is stored with
  `en`; a payload without the field is English; `language=fr` is 422 `VALIDATION_ERROR` on both routes.
- [x] **Green**; the whole-API parity tests pass. Commit
  `feat(ai): write batch narratives in the reader's language`.

## 5. [x] The interface

- [x] **Red**, `auditApi.test.ts`, `batchApi.test.ts`: `?language=pt-BR` with and without `force`; the
  field in the batch request.
- [x] **Red**, `ExecutiveReportPanel.test.tsx`: switching language asks for the other report, says it is
  being prepared, and a late answer of the first language is not shown; a regeneration in one language
  does not mark the other as regenerated.
- [x] **Red**, `localizeRulesFixture.test.ts`: in an AI text with `language: "pt-BR"`, engine sentences
  are translated and the model's are untouched; with `language: "en"`, nothing is.
- [x] **Red**, `BatchPanelPtBR.test.tsx`: an English AI narrative has `lang="en"` on the Portuguese
  page; a Portuguese one on the English page has `lang="pt-BR"`; a translated text has none.
- [x] **Green**: the load key and the regenerations of the panel are per job and language. Commit
  `feat(web): ask for AI text in the language of the page`.
- [x] `npm run lint`, `npx tsc --noEmit`, `npx vitest run`, and the e2e flow against the built image.

## 6. [x] Outside the test suite

- [x] `scripts/vertex_smoke_test.py`: `--language`, and one executive report besides the three batches.
- [x] Both READMEs, and `CLAUDE.md`: §6 one row; §7 the rule of one report per language; §8 the backlog
  item goes, and one gotcha: a new pattern of the guard is needed in both tables.
- [x] All the gates of `CLAUDE.md` §5. Review of the whole branch, in the session.
- [x] **By the user**, with their Google credentials: the smoke test with `--language pt-BR` and with
  `en`. All of it passes with no fallback, and the output says the tokens and the seconds. A refused
  figure is a missing pattern: a test first, then the table.
  - 2026-12-24, `pt-BR`: 4 of 4 passed, 155 figures read, none refused, 7 to 16 s.
  - 2026-12-24, `en`: 2 of 4 passed, 74 figures read, none refused. The card batch and the executive
    report got 429 `RESOURCE_EXHAUSTED` from Vertex AI, and so did every call of two later runs.
  - 2026-12-24, instead of a full pass in `en`: the two English reports of the samples in production,
    read by the new guard, 119 figures, none refused; after the deployment, a new English report
    written live by Gemini, none refused.
- [x] Pull request, after the smoke test. After the deployment: the Q3 sample in Portuguese with
  `is_fallback=false`, and the same report on a second visit. It counts towards the 15 of the day.
  - 2026-12-24, PR #68: both samples in Portuguese were written by Gemini, and a second visit got the
    same report.

## Review focus

- The old revision serves requests while `0008` is applied: it neither reads nor writes the columns.
- A visitor who switches language back and forth while the first report is being written: one
  generation per language, none lost.
- Portuguese prose that keeps an English figure from the JSON (`1,245.80`): refused, never shown.
- A Brazilian ledger read in English, and an English one in Portuguese: figures in the format of the
  text, not of the file.
- The day's ceiling reached between the two languages: the saved AI report of the other is untouched.
