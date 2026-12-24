// Mirrors the audit schemas in specs/openapi.yaml (components.schemas). Keep in sync by hand;
// backend/tests/unit/test_audit_schemas.py guards the server side of the contract.

export type AuditFileFormat = "CSV" | "XLSX";

export type AuditJobStatus = "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED";

export type AnomalyType =
  | "BENFORD_VIOLATION"
  | "OUTLIER_IQR"
  | "OUTLIER_MODIFIED_ZSCORE"
  | "DUPLICATE_EXACT"
  | "DUPLICATE_PARTIAL"
  | "FORMULA_INJECTION"
  | "MISSING_VALUE";

/** The languages the AI writes in. The rules engine writes English only. */
export type ProseLanguage = "en" | "pt-BR";

export type AnomalySeverity = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";

export type ColumnInferredType = "NUMERIC" | "CATEGORICAL" | "DATETIME" | "BOOLEAN" | "EMPTY";

export type BenfordStatus = "CONFORMS" | "VIOLATION" | "INSUFFICIENT_SAMPLE_SIZE";

/** Job summary as returned by POST /api/v1/audits and the polling/list endpoints. */
export interface AuditJobResponse {
  id: string;
  /** null for shared, preloaded demo sample jobs. */
  user_id: string | null;
  is_sample: boolean;
  filename: string;
  file_format: AuditFileFormat;
  file_size_bytes: number;
  status: AuditJobStatus;
  /** Populated once the job is COMPLETED. */
  row_count: number | null;
  column_count: number | null;
  anomaly_count: number;
  /** User-safe failure reason when status is FAILED. */
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface AuditJobListResponse {
  items: AuditJobResponse[];
  total: number;
}

export interface ColumnProfile {
  /** Sanitized, deduplicated column identifier. */
  name: string;
  /** Header text before sanitization. */
  raw_name: string;
  inferred_type: ColumnInferredType;
  non_null_count: number;
  missing_count: number;
  missing_ratio: number;
  unique_count: number;
  mean: number | null;
  median: number | null;
  std_dev: number | null;
  min_value: number | null;
  max_value: number | null;
  iqr: number | null;
  mad: number | null;
}

export interface BenfordDigitStat {
  /** Leading digit, 1 to 9. */
  digit: number;
  observed_count: number;
  observed_ratio: number;
  expected_ratio: number;
  expected_count: number;
}

export interface BenfordColumnAnalysis {
  column_name: string;
  eligible: boolean;
  sample_size: number;
  chi_square: number | null;
  p_value: number | null;
  critical_value: number;
  conforms: boolean | null;
  status: BenfordStatus;
  digit_distribution: BenfordDigitStat[];
}

export interface AuditMetadataSummary {
  sheet_name: string | null;
  sanitized_headers: string[];
  key_columns_used: string[];
  /** Exact total, even when more than the persisted cap (1,000). */
  total_detected_anomalies: number;
  persisted_anomaly_count: number;
  anomaly_counts_by_type: Record<string, number>;
  anomaly_counts_by_severity: Record<string, number>;
  columns: ColumnProfile[];
  benford_analyses: BenfordColumnAnalysis[];
}

export interface AnomalyResponse {
  id: string;
  audit_job_id: string;
  anomaly_type: AnomalyType;
  severity: AnomalySeverity;
  /** Row of the sheet as Excel numbers it, header included; null for findings on a column. */
  row_index: number | null;
  column_name: string | null;
  /** Already formula-neutralized by the server. */
  observed_value: string;
  expected_or_threshold: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

export interface AuditReportResponse {
  job: AuditJobResponse;
  metadata_summary: AuditMetadataSummary | null;
  anomalies: AnomalyResponse[];
  total_anomalies: number;
  limit: number;
  offset: number;
}

// --- Feature 003: executive financial report (GET /api/v1/audits/{job_id}/executive-report) ---

export type ExecutiveRemediationPriority = "IMMEDIATE" | "SHORT_TERM" | "MEDIUM_TERM";

/** Exact anomaly counts per severity, reconciled with the job's metadata_summary. */
export interface ExecutiveSeverityBreakdown {
  CRITICAL: number;
  HIGH: number;
  MEDIUM: number;
  LOW: number;
}

export interface ExecutiveKeyPattern {
  anomaly_type: AnomalyType;
  severity: AnomalySeverity;
  affected_columns: string[];
  /** Reconciled with metadata_summary.anomaly_counts_by_type. */
  anomaly_count: number;
  headline: string;
  narrative: string;
  financial_risk_impact: string;
}

export interface ExecutiveRemediationAction {
  priority: ExecutiveRemediationPriority;
  control_area: string;
  action: string;
}

export interface ExecutiveReportResponse {
  job_id: string;
  executive_summary: string;
  /** Computed deterministically by the server, never by the model. */
  total_calculated_financial_exposure: number;
  /** ISO currency code, e.g. "USD". */
  exposure_currency: string;
  /** Monetary column the exposure was summed over; null when there is none. */
  exposure_column: string | null;
  total_anomalies: number;
  severity_breakdown: ExecutiveSeverityBreakdown;
  key_patterns: ExecutiveKeyPattern[];
  priority_remediation_actions: ExecutiveRemediationAction[];
  /** e.g. "gemini-4-hydrogen" or "deterministic-fallback-v1". */
  model_name: string;
  is_fallback: boolean;
  generated_at: string;
  /** Of the prose; always "en" when `is_fallback`. */
  language: ProseLanguage;
}

/**
 * `GET /audits/{job_id}/export` when the server signs a download URL (production and staging).
 * The browser downloads `download_url` directly; locally the workbook itself is streamed.
 */
export interface AuditExportSignedUrlResponse {
  /** Time-limited (60-second) GCS Signed URL v4 with an attachment disposition. */
  download_url: string;
  /** ISO-8601 UTC expiry of the signed URL. */
  expires_at: string;
  /** Sanitized attachment filename, e.g. "ledger_audit_report.xlsx". */
  filename: string;
}
