# Brazilian ledgers: design

**Date**: 2026-12-24 · **Type**: user-directed, "decimal-comma CSVs" of the `GEMINI.md` §6 backlog ·
**Status**: approved on 2026-12-24, with the review of `agy`; the code waits for the spec amendments ·
**Branch**: `feat/brazilian-numbers-and-ai-language`, shared with `2026-12-24-ai-language-design.md`

Backend only: no change to the API, its contract, the database or the interface.

## What was measured

`sample_data/demo_ledger_anomalies.csv` (63 rows), rewritten the way Excel in Portuguese saves it:
`;` between columns, `1.245,80` for amounts, then Portuguese headers too. The rules below ran as a
throwaway prototype on the real engine.

| The same ledger | Findings today | With the number rule | With the header words too |
| :--- | ---: | ---: | ---: |
| Original | 12 | 12 | 12 |
| Brazilian numbers | 8, one of them false | 12 | 12 |
| Brazilian numbers and headers | 7, one of them false | 11 | 12 |
| Exposure, last case | none | none | 284,250.00 |

- What is lost today, with no warning: Benford's Law, every outlier and the exposure.
- The false finding is CRITICAL: `-1.245,80` is taken for a formula.
- `1.500` is read as 1.5, in any file.
- The `;` is not a problem: the delimiter was right in 36 of 36 generated files (9 layouts, 4 sizes).
- With the prototype in place, the 1,131 unit tests of the engine, the validator, the export, the
  reports, the batches and the samples pass, and the two demo samples come out identical.

## 1. Numbers

**Decision.** Each column has one format, point (`1,234.56`) or comma (`1.234,56`), decided by its
own values (missing and formula cells aside):

| The values fit | The column is read as |
| :--- | :--- |
| only one format | that format |
| both, with no separator (`850`) | the same number either way |
| both, with separators (`1.500`, `1,500`) | comma, if another column of the file fits only comma and none fits only point; otherwise point, as today |
| neither (`1.245,80` beside `1,245.80`) | text, as today |

- It applies to text cells, so to a CSV and to numbers stored as text in an .xlsx. Real Excel numbers
  have no format to guess.
- A thousands group never starts with zero, so `0,123` is 0.123 and no longer 123.
- `R$` joins `$ € £ ¥`; spaces may follow the symbol; the sign goes before it or after it
  (`-R$ 1.245,80`, `R$ -1.245,80`), never both; a symbol and a lone `-` (`R$ -`, how Excel's
  accounting format shows zero) is zero. These hold in both formats.
- A sign followed by a number in the comma format is no longer a formula. The pattern admits digits,
  separators, one currency symbol, an exponent and `%`, and nothing a spreadsheet could run.

The finding keeps the text of the cell (`1.245,80`); `details` and thresholds are numbers, as today.

## 2. Header words

**Problem.** The engine knows a money, date or document column by English words. It also reads only
ASCII letters: `preço` becomes `pre` and `o`.

**Decision.** Accents are removed before the words are compared, and these join the lists:

| List | Words |
| :--- | :--- |
| Money | valor, montante, preco, custo, saldo, pagamento, receita, despesa, debito, credito, liquido, bruto, tarifa, imposto, desconto, juros, multa, reais |
| Never money | codigo, cod, numero, data, hora, mes, ano, dia, periodo, cpf, cnpj, centro, quantidade, qtd, taxa, percentual, aliquota |
| Date or period | data, hora, mes, ano, dia, periodo, vencimento, emissao, competencia |
| Document (key) | numero, nota, nf, nfe, fatura, pedido, documento, doc, boleto, cheque |
| Party (key only beside another key) | conta, cpf, cnpj, codigo, cod, matricula, and the English `account` |

**Why the last list is new.** Copying the English rule, where `account` alone is a key, gave 192
false HIGH duplicates in a 200-row ledger with `data;conta;histórico;valor`: every entry of an
account after its first. With the party list it gives none, and `número NF` + `CNPJ` is still a key.
A header with a party word belongs to that list whatever else it has (`numero_conta`).

`account` leaves the identifier list for this one, by the ruling of `agy`: English ledgers have the same
false alarm today (188 in 200 rows). `Txn Ref` + `Account-No` is still a key, `Account No` is still kept
out of Benford's Law, and `account_balance` is still money.

**Currency.** A money column with a Portuguese word and no other currency in its header is BRL
instead of USD. `$` in a header now says USD, so `valor (US$)` is not taken for reais.

## 3. The model must not see, or write, two formats

- The numeral guard does not read `9.999.999,99` at all, so an invented figure written that way
  passes today, in English prose too. **Decision**: a figure that is a number only in the other format
  is refused, like any unknown figure.
- So that the model has no reason to write one, an outlier whose cell is not an English number goes
  into the prompt as the number the engine read (`1245.8`).
- The figures the guard accepts from a finding are read from that same prompt text, not from the cell:
  `1.245,80` would otherwise allow a `1.245` and an `80` the model never saw.

## Approaches considered

| | For | Against |
| :--- | :--- | :--- |
| **Each column by its values, the file settles the rest** (chosen) | Works for `,` `;` and tab, and for .xlsx text; no change for English files | One more pass over text cells |
| The delimiter decides: `;` means comma | Shortest | Wrong for the many systems that export `;` with a point |
| Ask on upload | Never guesses | Contract, screen and a question most people should not get |

## Specs: for `agy`, before the code

`specs/domain.md`, and the 002 documents that repeat it:

- §2.3: the table of section 1, and `-1.245,80` and `-R$ 1.245,80` among the signed literals;
- §2.4: the header words, the party list (with `account`) and the removal of accents (`TEMPORAL_TOKENS`
  is spelled out there); Benford's Law skips identifier, party and date columns alike, unless the header
  is money;
- §2.5: BRL from a Portuguese money word, USD from `$`, the guard's refusal of the other format, and its
  figures taken from the prompt text.

## Limits

- A list whose only key is a party column (`account_id`, `código`) no longer reports a repeated one as a
  partial duplicate, which `account_id` does today. Naming the column in the upload form brings it back.
- `taxa` is a rate and a fee: `valor_taxa` is not counted as money.
- `1.500` stays 1.5 when nothing else in the file shows the format. The audit does not say which
  format it assumed.
- `31/12/2026` is still text, as `12/31/2026` is. It costs no finding.
- `valor`, `saldo` and `debito` are Spanish too: such a ledger is shown in BRL, where today it is USD.
- A header with the word `no` ("saldo no banco") is not seen as money, because of the English `no.`.
- The export writes `1.245,80` as text, as it does `1,245.80`.
- Audits already stored do not change; the file has to be uploaded again.
- Cost: 100,000 rows with three money columns took about 2 s in the prototype, against 1.5 s
  without the new pass.
