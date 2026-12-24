// Mirrors the feature 004 schemas in specs/openapi.yaml (components.schemas). Keep in sync by
// hand; backend/tests/unit/test_batch_schemas.py guards the server side of the contract.

import type { AnomalySeverity, ProseLanguage } from "./audit";

export type BatchEvaluationStatus = "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED";

export type BatchEvaluationMode = "INTELLIGENT" | "DETERMINISTIC_FALLBACK";

export type BatchRiskTier = "LOW" | "MODERATE" | "ELEVATED" | "CRITICAL";

export type TransactionAnomalyCategory =
  | "AMOUNT_OUTLIER"
  | "DUPLICATE_TRANSACTION"
  | "ROUND_NUMBER_SPIKE"
  | "THRESHOLD_SPLITTING"
  | "SUSPICIOUS_DESCRIPTION_OR_INJECTION";

/** One transaction of a submitted batch. */
export interface TransactionItemInput {
  /** 1 to 128 characters after trimming. */
  transaction_id: string;
  /** A date or ISO-8601 timestamp, 4 to 64 characters. */
  timestamp: string;
  /** Finite; may be negative. */
  amount: number;
  /** 1 to 255 characters after trimming. */
  counterparty: string;
  /** At most 128 characters. */
  category?: string | null;
  /** At most 500 characters. */
  description?: string | null;
}

/** Body of POST /api/v1/batches. */
export interface TransactionBatchCreateRequest {
  batch_name: string;
  /** Uppercase ISO 4217 code; the server defaults it to "USD". */
  currency?: string;
  /** For the AI's text; the server defaults it to "en". */
  language?: ProseLanguage;
  /** true (the server default) evaluates now and answers 201; false queues and answers 202. */
  sync?: boolean;
  /** 1 to 1,000 transactions. */
  transactions: TransactionItemInput[];
}

export interface FlaggedTransactionAnomalyResponse {
  id: string;
  batch_evaluation_id: string;
  /** Already formula-neutralized by the server, like `counterparty`. */
  transaction_id: string;
  /** 1-based position of the transaction in the submitted batch. */
  row_index: number;
  anomaly_category: TransactionAnomalyCategory;
  severity: AnomalySeverity;
  /** Clamped by the server to 0.0–1.0. */
  confidence_score: number;
  amount: number;
  counterparty: string;
  transaction_timestamp: string;
  audit_flags: string[];
  explanation: string;
  created_at: string;
}

/** A batch evaluation as listed by GET /api/v1/batches (no flagged anomalies). */
export interface TransactionBatchEvaluationSummaryResponse {
  id: string;
  /** null for shared, preloaded demo sample batches. */
  user_id: string | null;
  is_sample: boolean;
  batch_name: string;
  status: BatchEvaluationStatus;
  evaluation_mode: BatchEvaluationMode;
  is_fallback: boolean;
  /** e.g. "gemini-4-hydrogen" or "deterministic-fallback-v1". */
  model_name: string;
  currency: string;
  /** Of the narrative and the AI's explanations; always "en" when `is_fallback`. */
  language: ProseLanguage;
  total_transactions: number;
  /** Sum of the absolute amounts of every transaction; computed by the server. */
  total_monetary_volume: number;
  /** Sum of the absolute amounts of the flagged transactions; computed by the server. */
  total_anomalous_exposure: number;
  /** Clamped by the server to 0.0–100.0. */
  batch_risk_score: number;
  risk_tier: BatchRiskTier;
  anomaly_count: number;
  summary_narrative: string;
  /** User-safe failure reason when status is FAILED. */
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

/** A batch evaluation with its flagged anomalies (POST /batches, GET /batches/{batch_id}). */
export interface TransactionBatchEvaluationResponse
  extends TransactionBatchEvaluationSummaryResponse {
  anomalies: FlaggedTransactionAnomalyResponse[];
}

export interface TransactionBatchEvaluationListResponse {
  items: TransactionBatchEvaluationSummaryResponse[];
  total: number;
}

/** GET /api/v1/health: the unauthenticated readiness probe. */
export interface HealthResponse {
  status: "ok";
  service: string;
  environment: "local" | "staging" | "production";
  version: string;
}
