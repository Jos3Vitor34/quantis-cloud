import { describe, expectTypeOf, it } from "vitest";

import type { AnomalySeverity, ProseLanguage } from "../src/types/audit";
import type {
  BatchEvaluationMode,
  BatchEvaluationStatus,
  BatchRiskTier,
  FlaggedTransactionAnomalyResponse,
  HealthResponse,
  TransactionAnomalyCategory,
  TransactionBatchCreateRequest,
  TransactionBatchEvaluationListResponse,
  TransactionBatchEvaluationResponse,
  TransactionBatchEvaluationSummaryResponse,
  TransactionItemInput,
} from "../src/types/batch";

describe("batch types mirror specs/openapi.yaml", () => {
  it("enums are closed string unions", () => {
    expectTypeOf<BatchEvaluationStatus>().toEqualTypeOf<
      "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED"
    >();
    expectTypeOf<BatchEvaluationMode>().toEqualTypeOf<"INTELLIGENT" | "DETERMINISTIC_FALLBACK">();
    expectTypeOf<BatchRiskTier>().toEqualTypeOf<"LOW" | "MODERATE" | "ELEVATED" | "CRITICAL">();
    expectTypeOf<TransactionAnomalyCategory>().toEqualTypeOf<
      | "AMOUNT_OUTLIER"
      | "DUPLICATE_TRANSACTION"
      | "ROUND_NUMBER_SPIKE"
      | "THRESHOLD_SPLITTING"
      | "SUSPICIOUS_DESCRIPTION_OR_INJECTION"
    >();
  });

  it("TransactionItemInput requires the four core fields and leaves the rest optional", () => {
    expectTypeOf<TransactionItemInput>().toEqualTypeOf<{
      transaction_id: string;
      timestamp: string;
      amount: number;
      counterparty: string;
      category?: string | null;
      description?: string | null;
    }>();
  });

  it("TransactionBatchCreateRequest defaults currency and sync on the server", () => {
    expectTypeOf<TransactionBatchCreateRequest>().toEqualTypeOf<{
      batch_name: string;
      currency?: string;
      language?: ProseLanguage;
      sync?: boolean;
      transactions: TransactionItemInput[];
    }>();
  });

  it("FlaggedTransactionAnomalyResponse is one flagged entry of a batch", () => {
    expectTypeOf<FlaggedTransactionAnomalyResponse>().toEqualTypeOf<{
      id: string;
      batch_evaluation_id: string;
      transaction_id: string;
      row_index: number;
      anomaly_category: TransactionAnomalyCategory;
      severity: AnomalySeverity;
      confidence_score: number;
      amount: number;
      counterparty: string;
      transaction_timestamp: string;
      audit_flags: string[];
      explanation: string;
      created_at: string;
    }>();
  });

  it("TransactionBatchEvaluationSummaryResponse is the evaluation without its anomalies", () => {
    expectTypeOf<TransactionBatchEvaluationSummaryResponse>().toEqualTypeOf<{
      id: string;
      user_id: string | null;
      is_sample: boolean;
      batch_name: string;
      status: BatchEvaluationStatus;
      evaluation_mode: BatchEvaluationMode;
      is_fallback: boolean;
      model_name: string;
      currency: string;
      language: ProseLanguage;
      total_transactions: number;
      total_monetary_volume: number;
      total_anomalous_exposure: number;
      batch_risk_score: number;
      risk_tier: BatchRiskTier;
      anomaly_count: number;
      summary_narrative: string;
      error_message: string | null;
      created_at: string;
      updated_at: string;
      completed_at: string | null;
    }>();
    expectTypeOf<TransactionBatchEvaluationSummaryResponse>().not.toHaveProperty("anomalies");
    expectTypeOf<TransactionBatchEvaluationSummaryResponse>().not.toHaveProperty("storage_key");
  });

  it("TransactionBatchEvaluationResponse adds the flagged anomalies to the summary", () => {
    expectTypeOf<TransactionBatchEvaluationResponse>().toExtend<TransactionBatchEvaluationSummaryResponse>();
    expectTypeOf<
      Omit<TransactionBatchEvaluationResponse, "anomalies">
    >().toEqualTypeOf<TransactionBatchEvaluationSummaryResponse>();
    expectTypeOf<TransactionBatchEvaluationResponse["anomalies"]>().toEqualTypeOf<
      FlaggedTransactionAnomalyResponse[]
    >();
    expectTypeOf<TransactionBatchEvaluationResponse>().not.toHaveProperty("storage_key");
  });

  it("TransactionBatchEvaluationListResponse wraps summaries with a total", () => {
    expectTypeOf<TransactionBatchEvaluationListResponse>().toEqualTypeOf<{
      items: TransactionBatchEvaluationSummaryResponse[];
      total: number;
    }>();
  });

  it("HealthResponse reports an ok service in one of the three environments", () => {
    expectTypeOf<HealthResponse>().toEqualTypeOf<{
      status: "ok";
      service: string;
      environment: "local" | "staging" | "production";
      version: string;
    }>();
  });
});
