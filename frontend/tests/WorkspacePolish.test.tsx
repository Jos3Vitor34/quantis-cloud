import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { en } from "../src/i18n/en";
import {
  localizeAuditFlag,
  localizeBatchEvaluation,
  localizeExecutiveReport,
  localizeExpectedThreshold,
} from "../src/i18n/localizeRules";
import { ptBR } from "../src/i18n/ptBR";
import { anomaly, executiveReport, job, report } from "./auditFixtures";
import { WIRE_SAMPLE_ID, batchEvaluation, summaryOf } from "./batchFixtures";
import {
  TEST_API,
  jsonResponse,
  openDemoWorkspaceInPortuguese,
  routeWorkspace,
} from "./i18nTestUtils";

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("rules localization (PT and EN)", () => {
  it("localizes technical and dynamic audit flags while preserving readable labels in EN and PT", () => {
    expect(localizeAuditFlag("just-below-5000-approval-limit", "pt-BR", ptBR)).toBe(
      "Logo abaixo do limite de aprovação de 5.000",
    );
    expect(localizeAuditFlag("just-below-5000-approval-limit", "en", en)).toBe(
      "Just below 5,000 approval limit",
    );
    expect(localizeAuditFlag("high-risk-keyword:urgent-wire", "pt-BR", ptBR)).toBe(
      "Palavra-chave de alto risco: transferência urgente",
    );
    expect(localizeAuditFlag("high-risk-keyword:urgent-wire", "en", en)).toBe(
      "High-risk keyword: urgent wire",
    );
    expect(localizeAuditFlag("DUPLICATE_OF_ROW_4", "pt-BR", ptBR)).toBe("Duplicidade da linha 4");
    expect(localizeAuditFlag("DUPLICATE_OF_ROW_4", "en", en)).toBe("Duplicate of row 4");
    expect(localizeAuditFlag("MODIFIED_Z_SCORE_EXCEEDED", "pt-BR", ptBR)).toBe(
      "Z-score modificado excedido",
    );
  });

  it("localizes deterministic executive report summary, patterns, and remediation actions in Portuguese", () => {
    const raw = executiveReport({
      is_fallback: true,
      model_name: "deterministic-fallback-v1",
      executive_summary:
        "The deterministic audit of 362 data rows and 8 columns of Q3_ledger.xlsx detected 14 anomalies (1 CRITICAL, 6 HIGH, 1 MEDIUM, 6 LOW) across 4 anomaly classes. Statistical outliers on amount_usd total a calculated financial exposure of 283,900.00 USD. Benford's Law first-digit testing flags a violation in amount_usd. The most severe finding is executable spreadsheet payloads detected (CRITICAL, 1 finding), which should be remediated first. This summary was produced by the deterministic fallback engine from the audit's statistical results.",
      key_patterns: [
        {
          anomaly_type: "FORMULA_INJECTION",
          severity: "CRITICAL",
          affected_columns: ["memo"],
          anomaly_count: 1,
          headline: "Executable spreadsheet payloads detected",
          narrative:
            "1 record hold formula or command payloads (memo) that spreadsheet software could execute when the file is opened, including external URI or DDE calls.",
          financial_risk_impact:
            "Opening or circulating the file can run commands or leak data to third parties.",
        },
        {
          anomaly_type: "BENFORD_VIOLATION",
          severity: "HIGH",
          affected_columns: ["amount_usd"],
          anomaly_count: 1,
          headline: "First-digit distribution departs from Benford's Law",
          narrative:
            "1 column fail the Benford's Law first-digit test (amount_usd), which can indicate fabricated figures or amounts split to stay under approval thresholds.",
          financial_risk_impact:
            "Systematic manipulation can hide unauthorized spend below approval limits.",
        },
      ],
      priority_remediation_actions: [
        {
          priority: "IMMEDIATE",
          control_area: "Spreadsheet Formula Sanitization",
          action:
            "Quarantine the source file, neutralize every flagged cell as text, and block formula-prefixed values at the system export or upload boundary.",
        },
      ],
    });

    const localized = localizeExecutiveReport(raw, "pt-BR");
    expect(localized.executive_summary).toContain("A auditoria determinística de 362 linhas de dados");
    expect(localized.executive_summary).toContain("283.900,00 USD");
    expect(localized.executive_summary).toContain("O teste do primeiro dígito da Lei de Benford");
    expect(localized.key_patterns[0]?.headline).toBe(
      "Payloads executáveis detectados na planilha",
    );
    expect(localized.key_patterns[1]?.headline).toBe(
      "Distribuição do primeiro dígito diverge da Lei de Benford",
    );
    expect(localized.priority_remediation_actions[0]?.control_area).toBe(
      "Sanitização de Fórmulas em Planilhas",
    );
    expect(localizeExecutiveReport(raw, "en")).toBe(raw);
  });

  it("localizes deterministic batch narrative and transaction explanations in Portuguese", () => {
    const raw = batchEvaluation({
      summary_narrative:
        "3 of 20 transactions were flagged (1 CRITICAL, 2 HIGH), 58,585.50 USD of exposure (42.5% of the batch volume). The gravest finding is row 11 (suspicious description or injection, CRITICAL). Review the CRITICAL and HIGH entries before release.",
      anomalies: [
        {
          id: "a1",
          batch_evaluation_id: WIRE_SAMPLE_ID,
          row_index: 12,
          transaction_id: "TX-1012",
          counterparty: "Northwind Logistics",
          transaction_timestamp: "2026-10-15T09:35:00Z",
          amount: 4890,
          anomaly_category: "THRESHOLD_SPLITTING",
          severity: "HIGH",
          confidence_score: 0.78,
          audit_flags: ["just-below-5000-approval-limit", "high-risk-keyword:urgent-wire"],
          explanation:
            'The payment sits just below the 5,000 approval limit (85% to 99.9%), and the same counterparty received 2 such payments within 24 hours totalling 9,835.50, above the limit: a possible split to avoid approval. Review them together. The description or counterparty uses high-risk wording ("urgent wire") associated with control overrides. Confirm the approval trail.',
          created_at: "2026-10-15T10:00:00Z",
        },
      ],
    });

    const localized = localizeBatchEvaluation(raw, "pt-BR");
    expect(localized.summary_narrative).toContain("3 de 20 transações foram sinalizadas");
    expect(localized.summary_narrative).toContain("58.585,50 USD");
    expect(localized.anomalies[0]?.explanation).toContain(
      "O pagamento está logo abaixo do limite de aprovação de 5.000",
    );
    expect(localized.anomalies[0]?.explanation).toContain('"transferência urgente"');
    expect(localizeBatchEvaluation(raw, "en")).toBe(raw);
  });

  it("localizes formula injection explanation naturally and translates Findings expected/threshold assertions", () => {
    const raw = batchEvaluation({
      anomalies: [
        {
          id: "a-formula",
          batch_evaluation_id: WIRE_SAMPLE_ID,
          row_index: 12,
          transaction_id: "TX-1012",
          counterparty: "Juniper Data Centers",
          transaction_timestamp: "2026-10-14T11:50:00Z",
          amount: 2876.45,
          anomaly_category: "SUSPICIOUS_DESCRIPTION_OR_INJECTION",
          severity: "CRITICAL",
          confidence_score: 0.95,
          audit_flags: ["FORMULA_INJECTION_PREFIX"],
          explanation:
            "The description starts with a spreadsheet formula trigger (=, +, - or @) that could run when the ledger is opened in a spreadsheet; it is stored with a leading apostrophe. Verify where the entry came from.",
          created_at: "2026-10-14T12:00:00Z",
        },
      ],
    });
    const localized = localizeBatchEvaluation(raw, "pt-BR");
    expect(localized.anomalies[0]?.explanation).toContain("no editor de planilhas");

    expect(localizeExpectedThreshold("Plain value (no leading =, +, - or @)", "pt-BR")).toBe(
      "Valor simples (sem =, +, - ou @ no início)",
    );
    expect(localizeExpectedThreshold("Unique key (first seen at row 349)", "pt-BR")).toBe(
      "Chave única (primeira ocorrência na linha 349)",
    );
    expect(localizeExpectedThreshold("A value", "pt-BR")).toBe("Um valor preenchido");
    expect(localizeExpectedThreshold("Unique row", "pt-BR")).toBe("Linha única");
    expect(localizeExpectedThreshold("Within [-120.50, 10595.23]", "pt-BR")).toBe(
      "Dentro de [-120,50, 10595,23]",
    );
    expect(localizeExpectedThreshold("A value", "en")).toBe("A value");
  });
});

describe("workspace outline and sub-tab synchronization", () => {
  it("switches sub-tabs automatically when clicking items in the 'Nesta página' outline and keeps flags localized with raw tooltip", async () => {
    const sample = job({ is_sample: true, filename: "Q3_ledger.xlsx", anomaly_count: 2 });
    const findings = [
      anomaly("FORMULA_INJECTION", "CRITICAL", { observed_value: "'=HYPERLINK(1)" }),
      anomaly("DUPLICATE_EXACT", "MEDIUM", { column_name: null }),
    ];
    const evaluation = batchEvaluation({
      anomalies: [
        {
          id: "a-flag",
          batch_evaluation_id: WIRE_SAMPLE_ID,
          row_index: 5,
          transaction_id: "TX-9001",
          counterparty: "Northwind LLC",
          transaction_timestamp: "2026-10-15T10:00:00Z",
          amount: 4950,
          anomaly_category: "THRESHOLD_SPLITTING",
          severity: "HIGH",
          confidence_score: 0.78,
          audit_flags: ["just-below-5000-approval-limit", "high-risk-keyword:urgent-wire"],
          explanation:
            "The payment sits just below the 5,000 approval limit (85% to 99.9%), and the same counterparty received 2 such payments within 24 hours totalling 9,900.00, above the limit: a possible split to avoid approval. Review them together.",
          created_at: "2026-10-15T10:00:00Z",
        },
      ],
    });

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

    // Sub-tab bar is rendered without bottom sticky positioning
    const subTabs = screen.getByRole("tablist", { name: "Seções do relatório de auditoria" });
    expect(subTabs.className).not.toContain("bottom-");

    // Clicking "Gráfico de Benford" in the right-hand "Nesta página" sidebar activates Benford sub-tab
    const sidebar = screen.getByRole("complementary", { name: "Nesta página" });
    await userEvent.click(within(sidebar).getByRole("button", { name: "Gráfico de Benford" }));
    expect(within(subTabs).getByRole("tab", { name: "Lei de Benford" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("heading", { name: "Lei de Benford" })).toBeVisible();

    // Clicking "Achados" in the sidebar activates Findings & Columns sub-tab
    await userEvent.click(within(sidebar).getByRole("button", { name: "Achados" }));
    expect(within(subTabs).getByRole("tab", { name: /Achados e colunas/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("table", { name: "Achados" })).toBeVisible();

    // Clicking "Padrões de risco" returns to Risks & Remediation sub-tab
    await userEvent.click(within(sidebar).getByRole("button", { name: "Padrões de risco" }));
    expect(within(subTabs).getByRole("tab", { name: "Riscos e remediação" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("heading", { name: "Padrões de risco" })).toBeVisible();

    // Switch to Batches tab and verify localized evidence tags + original raw key tooltip
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));
    const belowTag = await screen.findByText("Logo abaixo do limite de aprovação de 5.000");
    expect(belowTag).toHaveAttribute("title", "just-below-5000-approval-limit");
    const kwTag = screen.getByText("Palavra-chave de alto risco: transferência urgente");
    expect(kwTag).toHaveAttribute("title", "high-risk-keyword:urgent-wire");
  });
});
