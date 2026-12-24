import type {
  AnomalyResponse,
  AnomalySeverity,
  AnomalyType,
  AuditJobResponse,
  AuditMetadataSummary,
  AuditReportResponse,
  BenfordColumnAnalysis,
  ExecutiveReportResponse,
} from "../src/types/audit";

const BENFORD_EXPECTED = [0.301, 0.176, 0.125, 0.097, 0.079, 0.067, 0.058, 0.051, 0.046];

export function job(overrides: Partial<AuditJobResponse> = {}): AuditJobResponse {
  const timestamp = "2026-11-05T12:00:00Z";
  return {
    id: "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b",
    user_id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
    is_sample: false,
    filename: "ledger.csv",
    file_format: "CSV",
    file_size_bytes: 2048,
    status: "COMPLETED",
    row_count: 63,
    column_count: 7,
    anomaly_count: 3,
    error_message: null,
    created_at: timestamp,
    updated_at: timestamp,
    completed_at: timestamp,
    ...overrides,
  };
}

/** Observed counts per digit 1-9; the ratios and expectations are derived from them. */
export function benford(
  columnName: string,
  observedCounts: number[],
  overrides: Partial<BenfordColumnAnalysis> = {},
): BenfordColumnAnalysis {
  const sampleSize = observedCounts.reduce((sum, count) => sum + count, 0);
  return {
    column_name: columnName,
    eligible: true,
    sample_size: sampleSize,
    chi_square: 6.84,
    p_value: 0.554,
    critical_value: 15.507313,
    conforms: true,
    status: "CONFORMS",
    digit_distribution: observedCounts.map((count, index) => ({
      digit: index + 1,
      observed_count: count,
      observed_ratio: sampleSize === 0 ? 0 : count / sampleSize,
      expected_ratio: BENFORD_EXPECTED[index] ?? 0,
      expected_count: (BENFORD_EXPECTED[index] ?? 0) * sampleSize,
    })),
    ...overrides,
  };
}

export const CONFORMING_AMOUNTS = benford("amount_usd", [127, 74, 53, 41, 33, 28, 25, 22, 19]);
export const DEVIATING_AMOUNTS = benford("amount_usd", [70, 40, 30, 150, 20, 18, 14, 12, 8], {
  chi_square: 329.93,
  p_value: 1.7e-66,
  conforms: false,
  status: "VIOLATION",
});

let anomalyCounter = 0;

export function anomaly(
  anomalyType: AnomalyType,
  severity: AnomalySeverity,
  overrides: Partial<AnomalyResponse> = {},
): AnomalyResponse {
  anomalyCounter += 1;
  return {
    id: `00000000-0000-4000-8000-${String(anomalyCounter).padStart(12, "0")}`,
    audit_job_id: "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b",
    anomaly_type: anomalyType,
    severity,
    row_index: 10,
    column_name: "amount_usd",
    observed_value: "1250.00",
    expected_or_threshold: "<= 900.00",
    details: null,
    created_at: "2026-11-05T12:00:00Z",
    ...overrides,
  };
}

export function summary(overrides: Partial<AuditMetadataSummary> = {}): AuditMetadataSummary {
  return {
    sheet_name: null,
    sanitized_headers: ["invoice_id", "amount_usd"],
    key_columns_used: ["invoice_id"],
    total_detected_anomalies: 3,
    persisted_anomaly_count: 3,
    anomaly_counts_by_type: { FORMULA_INJECTION: 1, OUTLIER_IQR: 1, MISSING_VALUE: 1 },
    anomaly_counts_by_severity: { CRITICAL: 1, HIGH: 1, LOW: 1 },
    columns: [
      {
        name: "invoice_id",
        raw_name: "Invoice ID",
        inferred_type: "CATEGORICAL",
        non_null_count: 63,
        missing_count: 0,
        missing_ratio: 0,
        unique_count: 62,
        mean: null,
        median: null,
        std_dev: null,
        min_value: null,
        max_value: null,
        iqr: null,
        mad: null,
      },
      {
        name: "amount_usd",
        raw_name: "amount_usd",
        inferred_type: "NUMERIC",
        non_null_count: 60,
        missing_count: 3,
        missing_ratio: 3 / 63,
        unique_count: 58,
        mean: 2140.5,
        median: 1870.25,
        std_dev: 990.1,
        min_value: 12.5,
        max_value: 98000,
        iqr: 1200,
        mad: 410,
      },
    ],
    benford_analyses: [CONFORMING_AMOUNTS],
    ...overrides,
  };
}

export function report(
  reportJob: AuditJobResponse,
  anomalies: AnomalyResponse[],
  overrides: Partial<AuditReportResponse> = {},
): AuditReportResponse {
  return {
    job: reportJob,
    metadata_summary: summary(),
    anomalies,
    total_anomalies: anomalies.length,
    limit: 25,
    offset: 0,
    ...overrides,
  };
}

/** A reconciled executive report (Vertex AI) for the reference ledger. */
export function executiveReport(
  overrides: Partial<ExecutiveReportResponse> = {},
): ExecutiveReportResponse {
  return {
    job_id: "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b",
    executive_summary:
      "The Q3 ledger carries a material formula injection payload and two extreme payments.",
    total_calculated_financial_exposure: 143000,
    exposure_currency: "USD",
    exposure_column: "amount",
    total_anomalies: 11,
    severity_breakdown: { CRITICAL: 1, HIGH: 5, MEDIUM: 3, LOW: 2 },
    key_patterns: [
      {
        anomaly_type: "FORMULA_INJECTION",
        severity: "CRITICAL",
        affected_columns: ["memo"],
        anomaly_count: 1,
        headline: "Executable payload in the memo column",
        narrative: "One memo cell holds a DDE command that runs when the file is opened.",
        financial_risk_impact: "Opening the file can run commands on a reviewer's machine.",
      },
      {
        anomaly_type: "OUTLIER_IQR",
        severity: "HIGH",
        affected_columns: ["amount"],
        anomaly_count: 2,
        headline: "Two payments far outside the normal range",
        narrative: "Rows 55 and 56 sit beyond the interquartile fences of the amount column.",
        financial_risk_impact: "Possible overpayment of 143,000 USD.",
      },
    ],
    priority_remediation_actions: [
      {
        priority: "IMMEDIATE",
        control_area: "Spreadsheet Formula Sanitization",
        action: "Quarantine the file and neutralize the flagged memo cell.",
      },
      {
        priority: "SHORT_TERM",
        control_area: "Transaction Review Thresholds",
        action: "Review both outlier payments with their approvers.",
      },
      {
        priority: "MEDIUM_TERM",
        control_area: "Master Data Completeness Controls",
        action: "Make the vendor name mandatory at data entry.",
      },
    ],
    model_name: "gemini-2.5-flash",
    is_fallback: false,
    generated_at: "2026-11-06T12:00:00Z",
    language: "en",
    ...overrides,
  };
}
