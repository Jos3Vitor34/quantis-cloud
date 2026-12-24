import { describe, expect, it } from "vitest";

import {
  localizeAuditFlag,
  localizeBatchEvaluation,
  localizeExecutiveReport,
  localizeExpectedThreshold,
  localizeObservedValue,
} from "../src/i18n/localizeRules";
import { ptBR } from "../src/i18n/ptBR";
import type { ExecutiveKeyPattern, ExecutiveReportResponse } from "../src/types/audit";
import { executiveReport } from "./auditFixtures";
import { batchEvaluation, flagged } from "./batchFixtures";
// Written by backend/tests/unit/test_rules_prose_fixture.py from the real rules engine.
import prose from "./fixtures/rulesEngineProse.json";

/** English words the rules engine writes that never occur in the Portuguese wording. */
const ENGLISH =
  /\b(the|of|and|were|was|with|from|for|this|that|are|is|row|rows|column|columns|value|values|above|below|within|review|payment|payments|transaction|transactions|finding|findings|duplicate|unique|plain|missing|share|batch|flagged|exposure|leading|limit|blank|every|same)\b/i;

function englishLeftIn(texts: readonly string[]): string[] {
  return texts.filter((text) => ENGLISH.test(text));
}

const fallbackReports = prose.audits.map(
  (audit) => audit.executive_report as unknown as ExecutiveReportResponse,
);

function batchOf(entry: (typeof prose.batches)[number], isFallback = true) {
  return batchEvaluation({
    is_fallback: isFallback,
    summary_narrative: entry.summary_narrative,
    anomalies: entry.anomalies.map((item, index) =>
      flagged({
        id: `a${String(index)}`,
        explanation: item.explanation,
        audit_flags: item.audit_flags,
      }),
    ),
  });
}

describe("pt-BR translation of the real rules-engine prose", () => {
  it.each(fallbackReports.map((report) => [report.job_id, report] as const))(
    "translates every sentence of the deterministic report %s",
    (_id, report) => {
      const localized = localizeExecutiveReport(report, "pt-BR");
      const texts = [
        localized.executive_summary,
        ...localized.key_patterns.flatMap((p) => [p.headline, p.narrative, p.financial_risk_impact]),
        ...localized.priority_remediation_actions.flatMap((a) => [a.control_area, a.action]),
      ];
      expect(englishLeftIn(texts)).toEqual([]);
    },
  );

  it("translates every finding threshold the engine writes", () => {
    const thresholds = prose.audits.flatMap((audit) => audit.expected_or_threshold);
    expect(englishLeftIn(thresholds.map((value) => localizeExpectedThreshold(value, "pt-BR")))).toEqual(
      [],
    );
  });

  it("translates every observed value the engine writes itself", () => {
    const values = prose.audits.flatMap((audit) => audit.engine_observed_values);
    expect(values.length).toBeGreaterThan(0);
    expect(englishLeftIn(values.map((value) => localizeObservedValue(value, "pt-BR")))).toEqual([]);
    expect(values.map((value) => localizeObservedValue(value, "en"))).toEqual(values);
  });

  it.each(prose.batches.map((entry) => [entry.name, entry] as const))(
    "translates the narrative, explanations and flags of the deterministic batch %s",
    (_name, entry) => {
      const localized = localizeBatchEvaluation(batchOf(entry), "pt-BR");
      const texts = [
        localized.summary_narrative,
        ...localized.anomalies.map((item) => item.explanation),
        ...entry.anomalies.flatMap((item) =>
          item.audit_flags.map((flag) => localizeAuditFlag(flag, "pt-BR", ptBR)),
        ),
      ];
      expect(englishLeftIn(texts)).toEqual([]);
    },
  );
});

describe("model-written prose stays as the model wrote it", () => {
  it("leaves an AI-enriched executive report untouched in pt-BR", () => {
    const [deterministic] = fallbackReports;
    const aiWritten = executiveReport({
      ...deterministic,
      is_fallback: false,
      model_name: "gemini-4-hydrogen",
    });
    expect(localizeExecutiveReport(aiWritten, "pt-BR")).toEqual(aiWritten);
  });

  it("leaves an AI-enriched batch evaluation untouched in pt-BR", () => {
    const aiWritten = batchOf(prose.batches[0] as (typeof prose.batches)[number], false);
    expect(localizeBatchEvaluation(aiWritten, "pt-BR")).toEqual(aiWritten);
  });

  // A class the model left out, or a finding after the 15th, keeps the engine's sentences.
  it("translates the engine's sentences in a Portuguese executive report, and only those", () => {
    const byModel: ExecutiveKeyPattern = {
      anomaly_type: "FORMULA_INJECTION",
      severity: "CRITICAL",
      affected_columns: ["memo"],
      anomaly_count: 1,
      headline: "Fórmula executável na coluna memo",
      narrative: "Uma célula traz um comando DDE que roda ao abrir o arquivo.",
      financial_risk_impact: "Abrir o arquivo pode executar comandos.",
    };
    for (const deterministic of fallbackReports) {
      const mixed: ExecutiveReportResponse = {
        ...deterministic,
        is_fallback: false,
        language: "pt-BR",
        executive_summary: "O razão precisa de uma revisão: 1.234,56 dólares em risco.",
        key_patterns: [byModel, ...deterministic.key_patterns],
      };

      const localized = localizeExecutiveReport(mixed, "pt-BR");

      expect(localized.executive_summary).toBe(mixed.executive_summary);
      expect(localized.key_patterns[0]).toEqual(byModel);
      expect(
        englishLeftIn(
          localized.key_patterns.flatMap((p) => [p.headline, p.narrative, p.financial_risk_impact]),
        ),
      ).toEqual([]);
      expect(localizeExecutiveReport(mixed, "en")).toEqual(mixed);
    }
  });

  it("translates the engine's sentences in a Portuguese batch, and only those", () => {
    const written = "O pagamento repete o da linha 14: confirme a fatura.";
    for (const entry of prose.batches) {
      const mixed = batchEvaluation({
        ...batchOf(entry, false),
        language: "pt-BR",
        summary_narrative: "O lote traz 1 pagamento com fórmula.",
        anomalies: [flagged({ explanation: written }), ...batchOf(entry).anomalies],
      });

      const localized = localizeBatchEvaluation(mixed, "pt-BR");

      expect(localized.summary_narrative).toBe(mixed.summary_narrative);
      expect(localized.anomalies[0]?.explanation).toBe(written);
      expect(englishLeftIn(localized.anomalies.map((item) => item.explanation))).toEqual([]);
      expect(localizeBatchEvaluation(mixed, "en")).toEqual(mixed);
    }
  });
});
