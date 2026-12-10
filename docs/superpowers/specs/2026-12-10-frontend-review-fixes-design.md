# Frontend review fixes after the Night Ledger redesign (2026-12-10)

User-directed follow-up to PR #34 (`agy`'s Night Ledger redesign). The user asked for every problem and suggestion from the review to be fixed. No `tasks.md` exists for this work.

## Problems found and decisions

| # | Problem (PR #34) | Decision |
| :--- | :--- | :--- |
| 1 | `i18n/localizeRules.ts` rewrote the model's prose too: it never checked `is_fallback`, so a Gemini report could come out half-translated. | Translate only when `is_fallback` is true; model prose stays as the model wrote it. |
| 2 | The translator matched backend wording by pattern, but its tests used hand-written sentences, so a backend wording change would silently show English. | `backend/tests/unit/test_rules_prose_fixture.py` writes `frontend/tests/fixtures/rulesEngineProse.json` from the real demo samples and `sample_data/demo_ledger_anomalies.csv`, and fails when the wording drifts (regenerate with `UPDATE_RULES_PROSE_FIXTURE=1`). `frontend/tests/localizeRulesFixture.test.ts` requires every sentence of it to reach Portuguese. |
| 3 | `Same values as row N in every column` and `(blank)` (engine-written observed values) stayed in English in the pt-BR findings table. | `localizeObservedValue`; `(blank)` renders as the muted Blank / Em branco, like an empty cell. |
| 4 | The outline's scroll-spy picked the section with the largest intersection ratio, so tall sections never won: "Executive report" stayed lit after a tab switch and "Risk patterns" never lit. | Light the lowest section whose top has passed a reading line at 30% of the viewport (this handles the 24px anchors nested in the executive section), the last one at the page bottom, and hold the tab's default section for 600 ms after a tab switch (scroll anchoring moves the page). |
| 5 | The pt-BR exposure `US$ 283.900,00` broke its cents onto a second line (fixed 16rem column, `overflow-wrap:anywhere`). | `KeyFigure` wraps only after a thousands separator (`<wbr>`); the exposure column is `auto` with a 16rem minimum and a 16rem caption. |
| 6 | The landing caption said "Instant access for recruiters" inside the product. | "No sign-up • Sample data preloaded • 1-hour session" / "Sem cadastro • Dados de exemplo prontos • Sessão de 1 hora". |
| 7 | The Source font packages stayed installed after the switch to Plus Jakarta Sans / DM Sans / Roboto Mono. | Removed; `designSystem.test.ts` checks that every installed `@fontsource` package is loaded by `main.tsx`. |
| 8 | `FRONTEND_DESIGN.md` and `CLAUDE.md` still described the Georgia/Source faces and the old theme rule. | Synced. |

## README (recruiter pass)

Both READMEs open with the live-demo link, a tour GIF (`docs/screenshots/demo-tour.gif`, 7 frames from the local stack) and three plain-language reasons the project matters, then a "By the numbers" table of verified figures. The 11-badge wall became CI, CD and license badges plus one stack line. The highlights no longer use internal feature numbers. The READMEs now say CI runs on pull requests to `main` and pushes to `main`, and that Gemini prose is not translated. Both gained an Author section. The screenshots were retaken at section tops in EN and PT, from the local stack (rules-engine reports).

## Open item for `agy`

AI-written reports are now shown in the model's language, which is English in pt-BR too. Asking the model to write in the visitor's locale is a prompt and contract change (Constitution Principle IV), so it is left to `agy`.
