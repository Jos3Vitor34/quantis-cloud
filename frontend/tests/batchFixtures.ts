import type {
  FlaggedTransactionAnomalyResponse,
  TransactionBatchEvaluationResponse,
  TransactionBatchEvaluationSummaryResponse,
} from "../src/types/batch";

export const WIRE_SAMPLE_ID = "e7364dc6-fc13-5529-8cb6-8b7abea39fbd";
export const CARD_SAMPLE_ID = "f63b3c43-abec-5df1-9c98-0b3cc9df82df";
export const SUBMITTED_ID = "8d2b8c1e-4f3a-4c5d-9e6f-7a8b9c0d1e2f";

export function flagged(
  overrides: Partial<FlaggedTransactionAnomalyResponse> = {},
): FlaggedTransactionAnomalyResponse {
  return {
    id: "1a2b3c4d-0000-4000-8000-000000000012",
    batch_evaluation_id: WIRE_SAMPLE_ID,
    transaction_id: "WIRE-2026Q4-0012",
    row_index: 12,
    anomaly_category: "SUSPICIOUS_DESCRIPTION_OR_INJECTION",
    severity: "CRITICAL",
    confidence_score: 0.95,
    amount: 2310.4,
    counterparty: "Lakeside Catering",
    transaction_timestamp: "2026-10-12T10:31:00Z",
    audit_flags: ["SUSPICIOUS_DESCRIPTION_OR_INJECTION", "FORMULA_INJECTION_PREFIX"],
    explanation:
      "The description starts with a spreadsheet formula trigger that could run when the " +
      "ledger is opened in a spreadsheet.",
    created_at: "2026-11-03T15:20:00.420000Z",
    ...overrides,
  };
}

export function batchSummary(
  overrides: Partial<TransactionBatchEvaluationSummaryResponse> = {},
): TransactionBatchEvaluationSummaryResponse {
  return {
    id: WIRE_SAMPLE_ID,
    user_id: null,
    is_sample: true,
    batch_name: "Q4_2026_Wire_Disbursements_Batch",
    status: "COMPLETED",
    evaluation_mode: "DETERMINISTIC_FALLBACK",
    is_fallback: true,
    model_name: "deterministic-fallback-v1",
    currency: "USD",
    language: "en",
    total_transactions: 60,
    total_monetary_volume: 348088.33,
    total_anomalous_exposure: 202556.8,
    batch_risk_score: 92.55,
    risk_tier: "CRITICAL",
    anomaly_count: 2,
    summary_narrative:
      "5 of 60 transactions were flagged. Review the CRITICAL and HIGH entries before release.",
    error_message: null,
    created_at: "2026-11-03T15:20:00Z",
    updated_at: "2026-11-03T15:20:00.420000Z",
    completed_at: "2026-11-03T15:20:00.420000Z",
    ...overrides,
  };
}

export function batchEvaluation(
  overrides: Partial<TransactionBatchEvaluationResponse> = {},
): TransactionBatchEvaluationResponse {
  return {
    ...batchSummary(),
    anomalies: [
      flagged(),
      flagged({
        id: "1a2b3c4d-0000-4000-8000-000000000037",
        transaction_id: "WIRE-2026Q4-0037",
        row_index: 37,
        anomaly_category: "THRESHOLD_SPLITTING",
        severity: "HIGH",
        confidence_score: 0.78,
        amount: 4890,
        counterparty: "Northwind Logistics LLC",
        audit_flags: ["THRESHOLD_SPLITTING", "JUST_BELOW_5000_APPROVAL_LIMIT"],
        explanation: "The payment sits just below the 5,000 approval limit.",
      }),
    ],
    ...overrides,
  };
}

export function cardSample(): TransactionBatchEvaluationResponse {
  return batchEvaluation({
    id: CARD_SAMPLE_ID,
    batch_name: "FY2026_Corporate_Card_Settlements",
    total_transactions: 40,
    total_monetary_volume: 178755.44,
    total_anomalous_exposure: 14418.37,
    batch_risk_score: 25.02,
    risk_tier: "MODERATE",
    anomaly_count: 1,
    summary_narrative: "2 of 40 transactions were flagged.",
    created_at: "2026-11-01T10:45:00Z",
    anomalies: [
      flagged({
        id: "1a2b3c4d-0000-4000-8000-000000000016",
        batch_evaluation_id: CARD_SAMPLE_ID,
        transaction_id: "CARD-FY2026-0016",
        row_index: 16,
        anomaly_category: "DUPLICATE_TRANSACTION",
        severity: "HIGH",
        confidence_score: 0.95,
        amount: 2418.37,
        counterparty: "Contoso Office Supply",
        audit_flags: ["DUPLICATE_TRANSACTION", "DUPLICATE_OF_ROW_15"],
        explanation: "Same counterparty, amount and date as row 15.",
      }),
    ],
  });
}

/** The list entry of a full evaluation (no anomalies). */
export function summaryOf(
  evaluation: TransactionBatchEvaluationResponse,
): TransactionBatchEvaluationSummaryResponse {
  const summary: Partial<TransactionBatchEvaluationResponse> = { ...evaluation };
  delete summary.anomalies;
  return summary as TransactionBatchEvaluationSummaryResponse;
}
