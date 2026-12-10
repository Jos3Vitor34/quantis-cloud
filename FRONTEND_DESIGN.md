# FRONTEND_DESIGN.md — Quantis Cloud UI Spec

> Status: design spec only. No `frontend/` code has changed. It is written for React 18, TypeScript strict and Tailwind v4 (`@theme` in `frontend/src/index.css`).
> Sources: `.refs/01-dashboard-linear.png`, `.refs/02-dashboard-mercury.png`, `.refs/03-dashboard-antigravity.png`, and the frontend as it stands after feature 004.
> Precedence: `specs/` and `CLAUDE.md` win over this file. Before touching any file in `frontend/src/`, load the frontend-design plugin and check Tailwind v4 against Context7 (CLAUDE.md §9).

## 1. What the references teach

| Pattern | Linear (01) | Mercury (02) | Antigravity (03) | What Quantis takes |
| :--- | :--- | :--- | :--- | :--- |
| **Visual hierarchy** | Text has three brightness levels: primary, secondary (the action in an activity line) and tertiary (timestamps, section names such as "Workspace"). Weight and size barely change. | One large figure (the balance) above small, quiet lists of accounts. | Panel titles are dark; the meta actions ("Open in Editor", "Collapse all") are pale grey and right-aligned. | Rank text by **ink level**, not by size. Each view gets one large figure. Meta actions are tertiary and sit on the right. |
| **Surface contrast** | Layers are separated by small luminance steps: canvas, then the sidebar and panel, then lifted cards (comments, the agent pane). Nothing has a shadow. | The app chrome is one surface, with cards a step lighter. | White panels sit on the canvas, and inputs and terminals use a light grey **inset** well. | Use three surfaces: **canvas**, **raised** and **sunken**. Depth comes from luminance plus a hairline, never from a shadow. |
| **1px borders** | Low-contrast 1px outlines go around the app frame, the panels, the comment cards, the inline `code` chip and the round icon buttons. | Secondary pill buttons have a 1px outline; the primary button is filled. | Hairlines separate the steps in a list ("Ran terminal command" / "Exit code 0"), and inputs have a 1px border. | Every container gets a 1px hairline. Use the strong rule for table headers and controls only. Fill one button per view; the others are outlined. |
| **Tabular type** | `1 / 84`, `+22 −10`, the IDs `DRV-8852`. Monospace is used only for real code (the branch names). | `$5,216,471⁰⁰`, with the cents set smaller. Amounts are right-aligned. | Monospace is used only for terminal output. | Use lining tabular figures everywhere. Monospace is for identifiers and payloads only. Set the cents of the key figure smaller. |
| **Status badges** | A small glyph plus a word, with no fill (the half-filled circle means "in progress"). Diff counts are coloured text. | Filter chips; a filled pill marks the primary action. | One solid dark pill ("NOVO"). Run state is muted text ("Running", "Exit code 0"). | Use **three separate badge grammars**: lifecycle (glyph + word), judgement (tinted chip) and provenance (outlined tag). See §4. |
| **Density** | Sidebar rows are about 32px; activity rows are about 24px with no dividers. | Account rows are about 24px, with right-aligned amounts and no zebra stripes. | Step lists are compact and numbered (here the content really is a sequence). | Table rows are 36px by default and 28px when compact. Rows have hairline dividers, no zebra stripes and right-aligned numbers. |

**Do not import from the references:** Mercury's photo hero and gradient chart fill, Antigravity's particle field and sparkle "new" pill, Linear's marketing-size headline, any glow, blur or `backdrop-filter`, and any `box-shadow`. These are marketing-page devices. Quantis is a working tool.

## 2. Direction: keep the ledger, adopt the discipline

The current UI already has an identity, the **audit ledger**: green-grey paper (`ledger`), ink, ruled lines (`rule`), a blue fountain pen (`pen`), a yellow highlighter (`flag`), and a display figure over a double rule for carried totals. The references are dark SaaS consoles. Copying them would make Quantis look like every other console. Instead, Quantis takes their *structure*: layered surfaces, hairlines, ink levels, dense tables and badge grammar. It keeps the ledger's *materials*.

- **Signature element (the one bold move):** the **carried total**, a display figure in lining tabular numerals over a 3px double rule. It is used only for the financial exposure and the batch risk score, once per view. Everything around it stays quiet.
- Themes: Light, Dark ("Night Ledger", §3.2) and System (the default, following the OS) are picked in the header (`ThemeSwitch`, `hooks/useTheme.ts`, stored only on an explicit choice). Both themes use the same semantic tokens.

## 3. Tokens (Tailwind v4 `@theme`)

Keep the existing token names so current classes and tests keep working. Add the semantic tokens below. Replace `text-ink/70` and `text-ink/75` with `ink-2` or `ink-3`: an opacity gives a different contrast on each surface.

### 3.1 Color

| Token | Light | Dark (phase 2) | Use |
| :--- | :--- | :--- | :--- |
| `--color-ledger` (canvas) | `#eef2ec` | `#111815` | Page background. |
| `--color-surface` *(new)* | `#fcfdfb` | `#18201c` | Panels, the table body, the list rail. |
| `--color-sunken` *(new)* | `#e4eae2` | `#0c120f` | Inputs, code and payload wells, table header row, row hover. |
| `--color-rule` | `#b9c7bc` → **`#c9d3cb`** | `#2a3530` | 1px hairlines: panel outlines, row dividers. |
| `--color-rule-strong` *(new)* | `#9fb0a4` | `#3d4a44` | Control borders, the table header's bottom rule, the scale frame. |
| `--color-ink` | `#14202b` | `#e6ece7` | Primary text and figures. |
| `--color-ink-2` *(new)* | `#45525e` (7.1:1 on canvas) | `#a9b5ae` | Secondary text: descriptions, units, the action in a meta line. |
| `--color-ink-3` *(new)* | `#5f6b76` (4.8:1 on canvas) | `#87948d` (5.7:1) | Tertiary text: timestamps, captions, column headers, meta actions. |
| `--color-pen` | `#1f4fd8` | `#7b9bff` | The single action colour: the primary button, links, focus, the selected item. |
| `--color-pen-deep` | `#173ba3` | `#a3b8ff` | Primary button hover and pressed. |
| `--color-pen-tint` *(new)* | `#dfe7fb` | `#1c2747` | Background of the selected list row (`aria-current`). |
| `--color-flag` | `#f3d98b` | `#4a3f1a` (text `#f3d98b`) | Highlighter: Medium severity, Moderate tier, Sample tag. |
| `--color-alarm` | `#f6d6d1` | `#3d1f1c` | High severity and Elevated tier tint. |
| `--color-error` | `#9b1c1c` | `#ff9a8f` | Critical severity, error text, Failed. |
| `--color-clear` *(new)* | `#1f6b45` | `#7fd1a3` | Complete, Benford "Conforms", a clean batch. |
| `--color-clear-tint` *(new)* | `#d8eadf` (5.2:1 with `clear`) | `#16301f` | Background of a clean result. |

Rules:
- **Subtle, purposeful depth (Modern Fintech / Living Ledger):** flat surfaces remain the default inside dense data tables, while top-level panels (`shadow-panel`), interactive controls (`shadow-control`), primary CTAs (`shadow-primary`), the sticky workspace header (`bg-surface/85 backdrop-blur-md`), and the login/register hero ambient radial wash (`.hero-ambient`) provide restrained spatial hierarchy. Avoid loud neon glows or saturated marketing gradients.
- Colour never carries meaning alone. Every severity, tier and status also has a word, and severity has a glyph as well (§4).
- One filled accent per view: the primary button. Every other control is outlined or plain text.
- Dark theme: override the same variables under `@media (prefers-color-scheme: dark)` and `[data-theme="dark"]`. The theme stays `@theme`, not `@theme inline`, so the utilities resolve the variables at runtime. Check this against Context7 first.

### 3.2 Typography

Every figure must set in lining, tabular numerals (`lnum tnum`), so the faces below were chosen for those features. (The first faces, Georgia and then the Source family, were replaced in the Night Ledger redesign, PR #34.)

| Role | Face | Package (self-hosted, no CDN) | Features |
| :--- | :--- | :--- | :--- |
| Display, headings, carried totals | **Plus Jakarta Sans** (variable, geometric) | `@fontsource-variable/plus-jakarta-sans` | `lnum tnum` on figures |
| UI and body | **DM Sans** (variable, Google Fonts geometric) | `@fontsource-variable/dm-sans` | `tnum` in tables |
| Identifiers only | **Roboto Mono** (variable) | `@fontsource-variable/roboto-mono` | none |

Self-hosting keeps the app free of third-party requests (no CSP origin is decided yet, CLAUDE.md §8). The fallbacks are `ui-sans-serif, system-ui, "Segoe UI"` (and `ui-monospace, Consolas` for identifiers); `tests/designSystem.test.ts` checks that every installed `@fontsource` package is one `main.tsx` loads.

**Scale** (the classical scale from *The Elements of Typographic Style*, in px, as size / line height):

| Step | Size / LH | Face, weight | Use |
| :--- | :--- | :--- | :--- |
| `caption` | 12 / 16 | Sans 500 | Scale ticks, footnotes. |
| `label` | 13 / 18 | Sans 500, `ink-3` | Column headers, field labels, `dt`. |
| `ui` | 14 / 20 | Sans 400 / 500 | **App default**: table cells, list rows, controls, badges. |
| `body` | 16 / 26 | Sans 400 | Narratives and explanations (prose, `max-w-[65ch]`). |
| `h3` | 18 / 24 | Display 600 | Section titles inside a panel. |
| `h2` | 21 / 28 | Display 600 | Panel titles. |
| `h1` | 24 / 32 | Display 600 | View title (the file or batch name). |
| `figure` | 36 / 40 | Display 400, `lnum tnum` | Carried totals (exposure, risk score). |
| `display` | 48 / 52 | Display 600, tracking −0.01em | Login headline only. |

- Labels are in sentence case. **Never uppercase tracked labels, never an eyebrow above a heading.** The section names in the refs ("Workspace", "Favorites") are sentence case too.
- Only weights 400, 500 and 600. Do not use bold to rank text; use ink levels.
- Monospace is **only** for transaction ids, upload keys and neutralized formula payloads (`'=HYPERLINK(...)`), shown in a `sunken` chip with a hairline, like Linear's inline `vehicle_state`. Do not use it for numbers, dates or labels.

### 3.3 Space, radius, borders, motion

- **Spacing:** a 4px grid. Use `gap-1` / `2` / `3` / `4` / `6` / `8` (4 to 32px). Panel padding is 16px (`p-4`), 24px at `md` and up. The gap between panels is 16px; between sections it is 32px.
- **Radius sets the level:** `0` for tables, rules and the risk scale; `2px` for badges and chips; `6px` for inputs and buttons; `8px` for panels and the drop tray. Nothing is larger. A fully round shape is only for the 28px icon buttons.
- **Borders:** always `1px`. `border-rule` on containers and row dividers, `border-rule-strong` on controls and the table header. `border-b-4 border-double border-ink` is reserved for carried totals.
- **Focus:** keep the current rule, `focus-visible:outline-2 outline-offset-2 outline-pen`, on every interactive element and on scrollable table regions.
- **Motion:** tactile 150ms `ease-out` transitions on interactive controls (`active:scale-[0.985]`, hover border/shadow lift), one orchestrated entrance (`animate-fade-up` + `animate-scan-row`) on the login/register hero, data-driven transitions on `BenfordChart` bars and `RiskScale` needle, and subtle shimmer skeletons while loading. Every animation respects `prefers-reduced-motion: reduce` (`motion-reduce:animate-none`, `motion-reduce:transition-none`).

## 4. Badge grammar

The three kinds of badge never share a style, so the reader can tell a lifecycle state, a judgement and a provenance tag apart at a glance.

| Kind | Applies to | Style | Example |
| :--- | :--- | :--- | :--- |
| **Lifecycle** (Linear's status glyph) | `AuditJobStatus`, `BatchEvaluationStatus` | No fill or border. A 12px SVG glyph in `ink-3` plus the word in `ink-2`, at `ui` size. Glyphs: empty circle = Pending / Queued; half circle = Running; check in a circle (`clear`) = Complete; cross in a circle (`error`) = Failed. | ◐ Running |
| **Judgement** (severity, risk tier) | `AnomalySeverity`, `BatchRiskTier` | A 2px-radius chip, `px-1.5 py-0.5`, 12px weight 600, with a **rank glyph** (four 2×8px bars, filled by rank) before the word. Critical / Critical tier: `bg-error text-white` (**the only solid chip**). High / Elevated: `bg-alarm text-error` with a `border-error/30` hairline. Medium / Moderate: `bg-flag text-ink`. Low / Low tier: `bg-surface text-ink` with a `border-rule-strong` hairline. | ▮▮▮▯ High |
| **Provenance** | Sample, AI-enriched vs. rules engine, evaluation mode | An outlined 2px-radius tag: `border-rule-strong text-ink-2`, 12px weight 500. "Sample" keeps its `flag` tint (it is the highlighter). | Rules engine |

The glyphs are inline SVG with `aria-hidden="true"`, and the word is always visible. `SeverityBadge` in `components/auditLabels.tsx` becomes the judgement chip, and a new `StatusMark` holds the lifecycle glyphs.

## 5. Data tables

These rules apply to `AnomalyTable`, the flagged transactions in `BatchAnomalyPanel`, the Benford digit table and the column profile.

- **Frame:** a `surface` panel with a 1px `rule` outline and 8px radius. The table inside has radius 0. A wide table scrolls inside its own focusable `role="region"` (the current pattern) and the page never scrolls sideways at 390px.
- **Header row:** `bg-sunken`, `label` step (13px, weight 500, `ink-3`), sentence case, a 1px `rule-strong` bottom border. No sticky header: the `overflow-x-auto` region is its own scroll container, so `sticky top-0` would never engage.
- **Rows:** 36px by default (`px-3 py-2`, 14px text). 28px compact (`py-1`) for the Benford digit table and the column profile. A 1px `rule` divider, no zebra stripes, and `hover:bg-sunken` only on rows that respond to a click.
- **Numbers:** `tabular-nums lining-nums`, right-aligned, with the header aligned the same way. Use a fixed number of decimals per column (amounts 2, percentages 1, scores 2). Show negatives with a true minus (U+2212). Put the currency code in the header ("Amount (USD)"), not in every cell.
- **Text:** left-aligned. Long identifiers wrap at `_ - .` (`Breakable`); free text is limited to `max-w-[16rem]` per cell. The neutralized formula payload uses the monospace chip.
- **Empty and partial cells:** "Whole column", "Whole row" and "Blank" in `ink-3`, not italic. Use italic only for titles of works.
- **Column order:** what the reader judges first. Severity, finding, location (row, column), the observed value, then the expected value or threshold.
- **Paging:** the range ("Showing 1–25 of 142 findings") in `ink-3`, tabular, on the left; outlined Previous / Next buttons on the right (`aria-disabled`, as today).

## 6. Layout

**Shell (≥ 1024px):** a two-pane workspace, like Linear's sidebar and detail.

```
┌──────────────────────────────────────────────────────────────────────┐
│ Quantis Cloud                   Demo session, 42 min left   Sign out │  48px, surface, 1px bottom rule
├───────────────┬──────────────────────────────────────────────────────┤
│ Audits        │ Q3_2026_Accounts_Payable_Ledger.xlsx   [Export]    │  h1 + meta actions on the right
│ ▸ Q3_2026_…   │ 362 rows, 8 columns  ✓ Complete  Sample             │  ink-2 meta line, glyph status
│   FY2026_…    │ ┌─────────────┐                                      │
│               │ │ 283,900.00  │  Exposure (USD)                      │  carried total (display face, double rule)
│ Batches       │ │ ═══════════ │                                      │
│   Q4_2026_…   │ └─────────────┘                                      │
│               │ Critical 1  High 6  Medium 1  Low 6                  │  judgement chips with counts
│ [Upload file] │ ┌ Findings ─────────────────────────────────────────┐ │
│               │ │ Severity  Finding        Row  Column   Value       │ │  sunken header
│  280px rail,  │ │ ▮▮▮▮ Crit Formula inj.   123  memo     '=HYPER…    │ │
│  surface,     │ └───────────────────────────────────────────────────┘ │
│  1px right    │  main: canvas, max-w-[1200px], 24px padding            │
└───────────────┴──────────────────────────────────────────────────────┘
```

- **As built (stage 3):** each workspace is its own master-detail region (`components/ui/MasterDetail.tsx`): "Spreadsheet audits", then "Transaction batches", each with a 280px rail (the list, then the form that adds an item) beside its detail pane. A single shared rail would need one selection across audits and batches. That would drop the separate auto-selection and polling each workspace has today, so the two stay independent. The 48px header holds the wordmark and the sign-out action.
- **Rail:** the audit and batch lists, newest first, under sentence-case group names in `ink-3`. Rows are two lines of 56px: the name in `ink` (`Breakable`), and the status glyph and date in `ink-3`. The selected row gets `bg-pen-tint` and `aria-current="true"`, with no side stripe. The upload and evaluate actions are pinned at the bottom of the rail.
- **Main:** left-aligned throughout. The view header is the title, an `ink-2` meta line, and meta actions right-aligned in `ink-3`. Below it come the carried total, the counts as chips, then panels stacked with a 16px gap. Prose blocks stay within 65ch.
- **< 1024px:** one column. The rail becomes a `<details>` or select-style list above the detail; the header keeps the wordmark and session actions only. At 390px there is no horizontal page scroll (CLAUDE.md §5), and 16px side padding.
- **Meta lines** are separate spans with a `gap-x-3`, or comma-joined words ("Elevated risk, 5 findings", as today). Do not join them with `·`.
- **Numbered markers** only where the content is a sequence (the remediation plan, ordered by priority, as the current `<ol>` does).

## 7. Component mapping (for the implementation task)

| File | Change |
| :--- | :--- |
| `src/index.css`, `src/main.tsx` | **Done (stage 2):** the §3 tokens, type scale and self-hosted fonts; existing names kept. |
| `components/ui/{Badges,DataTable,Surface}.tsx` | **Done (stage 2):** `StatusMark`, `JudgementChip`, `ProvenanceTag`; `TableRegion`, `DataTable`, `HeaderCell`, `Cell`, `Row`; `Panel`, `Inset`, `Identifier`. |
| `components/ui/{KeyFigure,MasterDetail}.tsx`, `controls.ts`, `layout.ts` | **Done (stage 3):** the carried total (`splitMinorUnits`; a narrow column wraps it only after a thousands separator, never inside the cents), the workspace layout, `buttonClass` / `FIELD` / `LINK` / `RAIL_ITEM`, and `PAGE_WIDTH`; `RowHeaderCell` added to `DataTable.tsx`. Every component and page below is migrated. |
| `components/auditLabels.tsx` | `SeverityBadge` → judgement chip with the rank glyph; add `StatusMark`; `SampleBadge` → provenance tag. |
| `components/AnomalyTable.tsx` | §5 frame, header and density; `Muted` loses italics and uses `ink-3`. |
| `components/BatchAnomalyPanel.tsx` | `RiskScale`: frame `rule-strong`, tier bands use the judgement tints, the marker stays an ink stroke (no glow), the figure moves to the `figure` step. The exposure becomes the carried total. |
| `components/ExecutiveReportPanel.tsx` | Exposure as the carried total; patterns and actions as hairline-divided lists in a `surface` panel. |
| `components/BenfordChart.tsx` | Flat bars (`ink-3`, or `error` where a digit deviates), expected value as an `ink` tick, no gradients; the digit table is compact. |
| `pages/WorkspacePage.tsx` | The §6 shell (rail and main) replaces the single `max-w-5xl` column. |
| `pages/LoginPage.tsx`, `RegisterPage.tsx` | Keep the `display` headline; the form sits in a `surface` panel with a 1px rule. |

**Key figure treatment:** `283,900` in `ink` at the `figure` step, then `.00` at 0.6em in `ink-2` on the same baseline. The currency code goes in the label, and a `border-b-4 border-double border-ink` sits under the figure. This is a ledger convention, not Mercury's superscript cents.

## 8. Acceptance checks for any UI task built on this spec

1. Text contrast: ≥ 4.5:1 on `ledger`, `surface` and `sunken`, and ≥ 3:1 for hairlines that mark a control's boundary (`rule-strong`). Check it again for dark mode.
2. A grep of `frontend/src` finds no hardcoded palette colors (`text-white`, `bg-slate-*`, etc.) outside `index.css`, and every custom animation honors `prefers-reduced-motion: reduce`.
3. Every severity, tier and status renders its word, and screen readers do not announce the glyph.
4. At 390px the page has no horizontal scroll, and tables scroll inside their own region.
5. Keyboard: there is a visible focus ring on every control and table region, and tab order follows reading order (rail, then main).
6. `npm run lint`, `npx tsc --noEmit` and `npx vitest run` pass. Tests that query by role or name must not change; only class names and markup inside components may.
7. Browser pass (Edge via `playwright-core`, CLAUDE.md §8) on the demo samples, in light and dark mode.
