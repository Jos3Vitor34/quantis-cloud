import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { en } from "../src/i18n/en";
import { ptBR } from "../src/i18n/ptBR";
import { anomaly, executiveReport, job, report } from "./auditFixtures";
import { WIRE_SAMPLE_ID, batchEvaluation, summaryOf } from "./batchFixtures";
import {
  TEST_API,
  jsonResponse,
  openDemoWorkspaceInPortuguese,
  routeWorkspace,
} from "./i18nTestUtils";

/** English interface strings that must never appear in the Portuguese workspace. */
const SENTINELS = [
  "Spreadsheet audits",
  "Transaction batches",
  "End demo session",
  "Findings",
  "Executive summary",
  "Evaluate batch",
  "Download Highlighted Excel",
  "Benford’s Law",
  "Benford's Law",
  "Sample",
  "Signed in as",
  "Rows",
  "Columns",
  "Severity",
  "Risk patterns",
  "Remediation plan",
  "Calculated financial exposure",
  "Batch risk score",
  "Confidence",
  "Leading digits",
  "Start audit",
  "Load the example batch",
  "out of 100",
  "finding",
];

/** Leaves that are the same in both languages on purpose. */
const SAME_IN_BOTH = new Set([
  "language.english",
  "language.portuguese",
  "language.englishShort",
  "language.portugueseShort",
]);

function leaves(value: unknown, path = ""): [string, unknown][] {
  if (typeof value === "object" && value !== null && !(value instanceof RegExp)) {
    return Object.entries(value).flatMap(([key, child]) =>
      leaves(child, path === "" ? key : `${path}.${key}`),
    );
  }
  return [[path, value]];
}

function rendered(value: unknown): string | null {
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "function") {
    // Every dictionary function formats numbers or strings; a number reads as both.
    return String((value as (...args: number[]) => unknown)(2, 2, 2, 2, 2));
  }
  return null;
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Portuguese dictionary", () => {
  it("has the same keys as the English one", () => {
    // English words only some error codes (else the server's English detail); Portuguese all.
    const keys = (dictionary: object) =>
      leaves(dictionary)
        .map(([path]) => path)
        .filter((path) => !path.startsWith("errors.codes."));
    expect(keys(ptBR)).toEqual(keys(en));
    for (const code of Object.keys(en.errors.codes)) {
      expect(ptBR.errors.codes).toHaveProperty(code);
    }
  });

  it("translates every leaf apart from the allow-list", () => {
    const english = new Map(leaves(en));
    const untranslated = leaves(ptBR)
      .filter(([path]) => !SAME_IN_BOTH.has(path))
      .filter(([path, value]) => {
        const text = rendered(value);
        return text !== null && text === rendered(english.get(path));
      })
      .map(([path]) => path);
    expect(untranslated).toEqual([]);
  });
});

describe("Portuguese workspace", () => {
  it("leaves no English interface string on screen", async () => {
    const sample = job({ is_sample: true, filename: "Q3_ledger.xlsx", anomaly_count: 2 });
    const findings = [
      anomaly("FORMULA_INJECTION", "CRITICAL", { observed_value: "'=HYPERLINK(1)" }),
      anomaly("DUPLICATE_EXACT", "MEDIUM", { column_name: null }),
    ];
    const evaluation = batchEvaluation();
    routeWorkspace(fetchMock, {
      [`GET ${TEST_API("/audits")}`]: () => jsonResponse({ items: [sample], total: 1 }),
      [`GET ${TEST_API(`/audits/${sample.id}/report`)}`]: () =>
        jsonResponse(report(sample, findings)),
      [TEST_API(`/audits/${sample.id}/executive-report`)]: () => jsonResponse(executiveReport()),
      [`GET ${TEST_API("/batches")}`]: () =>
        jsonResponse({ items: [summaryOf(evaluation)], total: 1 }),
      [`GET ${TEST_API(`/batches/${WIRE_SAMPLE_ID}`)}`]: () => jsonResponse(evaluation),
    });
    await openDemoWorkspaceInPortuguese();
    await screen.findByRole("heading", { name: "Resumo executivo" });
    await screen.findByRole("group", { name: "Exposição financeira calculada" });
    await userEvent.click(screen.getByRole("tab", { name: /Achados e colunas/ }));
    expect(within(screen.getByRole("table", { name: "Achados" })).getAllByRole("row").length).toBe(3);

    const checkNoEnglishSentinels = () => {
      // Backend content (narratives, explanations, flags, names) is English by design; strip it.
      const backend = [
        executiveReport().executive_summary,
        ...executiveReport().key_patterns.flatMap((pattern) => [
          pattern.headline,
          pattern.narrative,
          pattern.financial_risk_impact,
        ]),
        ...executiveReport().priority_remediation_actions.flatMap((step) => [
          step.control_area,
          step.action,
        ]),
        evaluation.summary_narrative,
        ...evaluation.anomalies.flatMap((finding) => [finding.explanation, ...finding.audit_flags]),
      ];
      let text = document.body.textContent;
      for (const content of backend) {
        text = text.split(content).join("");
      }
      const attributes = [...document.querySelectorAll("[aria-label], [title], [aria-valuetext]")]
        .flatMap((element) => [
          element.getAttribute("aria-label") ?? "",
          element.getAttribute("title") ?? "",
          element.getAttribute("aria-valuetext") ?? "",
        ])
        .join("\n");

      const found = SENTINELS.filter(
        (sentinel) => text.includes(sentinel) || attributes.includes(sentinel),
      );
      expect(found).toEqual([]);
    };

    checkNoEnglishSentinels();
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));
    await screen.findByRole("meter", { name: "Pontuação de risco do lote" });
    checkNoEnglishSentinels();
  });
});
