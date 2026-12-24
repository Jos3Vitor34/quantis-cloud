import { describe, expectTypeOf, it } from "vitest";

import type {
  AnomalyResponse,
  AnomalySeverity,
  AnomalyType,
  AuditExportSignedUrlResponse,
  AuditFileFormat,
  AuditJobListResponse,
  AuditJobResponse,
  AuditJobStatus,
  AuditMetadataSummary,
  AuditReportResponse,
  BenfordColumnAnalysis,
  BenfordDigitStat,
  BenfordStatus,
  ColumnInferredType,
  ColumnProfile,
  ExecutiveKeyPattern,
  ExecutiveRemediationAction,
  ExecutiveRemediationPriority,
  ExecutiveReportResponse,
  ExecutiveSeverityBreakdown,
  ProseLanguage,
} from "../src/types/audit";

describe("audit types mirror specs/openapi.yaml", () => {
  it("enums are closed string unions", () => {
    expectTypeOf<AuditFileFormat>().toEqualTypeOf<"CSV" | "XLSX">();
    expectTypeOf<AuditJobStatus>().toEqualTypeOf<
      "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED"
    >();
    expectTypeOf<AnomalyType>().toEqualTypeOf<
      | "BENFORD_VIOLATION"
      | "OUTLIER_IQR"
      | "OUTLIER_MODIFIED_ZSCORE"
      | "DUPLICATE_EXACT"
      | "DUPLICATE_PARTIAL"
      | "FORMULA_INJECTION"
      | "MISSING_VALUE"
    >();
    expectTypeOf<ProseLanguage>().toEqualTypeOf<"en" | "pt-BR">();
    expectTypeOf<AnomalySeverity>().toEqualTypeOf<"LOW" | "MEDIUM" | "HIGH" | "CRITICAL">();
    expectTypeOf<ColumnInferredType>().toEqualTypeOf<
      "NUMERIC" | "CATEGORICAL" | "DATETIME" | "BOOLEAN" | "EMPTY"
    >();
    expectTypeOf<BenfordStatus>().toEqualTypeOf<
      "CONFORMS" | "VIOLATION" | "INSUFFICIENT_SAMPLE_SIZE"
    >();
  });

  it("AuditJobResponse is the job summary without metadata_summary", () => {
    expectTypeOf<AuditJobResponse>().toEqualTypeOf<{
      id: string;
      user_id: string | null;
      is_sample: boolean;
      filename: string;
      file_format: AuditFileFormat;
      file_size_bytes: number;
      status: AuditJobStatus;
      row_count: number | null;
      column_count: number | null;
      anomaly_count: number;
      error_message: string | null;
      created_at: string;
      updated_at: string;
      completed_at: string | null;
    }>();
    expectTypeOf<AuditJobResponse>().not.toHaveProperty("metadata_summary");
  });

  it("AuditJobListResponse wraps jobs with a total", () => {
    expectTypeOf<AuditJobListResponse>().toEqualTypeOf<{
      items: AuditJobResponse[];
      total: number;
    }>();
  });

  it("ColumnProfile carries nullable numeric statistics", () => {
    expectTypeOf<ColumnProfile>().toEqualTypeOf<{
      name: string;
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
    }>();
  });

  it("Benford schemas describe the per-digit breakdown and the column verdict", () => {
    expectTypeOf<BenfordDigitStat>().toEqualTypeOf<{
      digit: number;
      observed_count: number;
      observed_ratio: number;
      expected_ratio: number;
      expected_count: number;
    }>();
    expectTypeOf<BenfordColumnAnalysis>().toEqualTypeOf<{
      column_name: string;
      eligible: boolean;
      sample_size: number;
      chi_square: number | null;
      p_value: number | null;
      critical_value: number;
      conforms: boolean | null;
      status: BenfordStatus;
      digit_distribution: BenfordDigitStat[];
    }>();
  });

  it("AuditMetadataSummary holds headers, exact totals, profiles and Benford analyses", () => {
    expectTypeOf<AuditMetadataSummary>().toEqualTypeOf<{
      sheet_name: string | null;
      sanitized_headers: string[];
      key_columns_used: string[];
      total_detected_anomalies: number;
      persisted_anomaly_count: number;
      anomaly_counts_by_type: Record<string, number>;
      anomaly_counts_by_severity: Record<string, number>;
      columns: ColumnProfile[];
      benford_analyses: BenfordColumnAnalysis[];
    }>();
  });

  it("AnomalyResponse is one finding with free-form details", () => {
    expectTypeOf<AnomalyResponse>().toEqualTypeOf<{
      id: string;
      audit_job_id: string;
      anomaly_type: AnomalyType;
      severity: AnomalySeverity;
      row_index: number | null;
      column_name: string | null;
      observed_value: string;
      expected_or_threshold: string;
      details: Record<string, unknown> | null;
      created_at: string;
    }>();
  });

  it("AuditReportResponse pages anomalies under the job and its summary", () => {
    expectTypeOf<AuditReportResponse>().toEqualTypeOf<{
      job: AuditJobResponse;
      metadata_summary: AuditMetadataSummary | null;
      anomalies: AnomalyResponse[];
      total_anomalies: number;
      limit: number;
      offset: number;
    }>();
  });
});

describe("executive report types mirror specs/openapi.yaml (feature 003)", () => {
  it("remediation priorities are the three horizons", () => {
    expectTypeOf<ExecutiveRemediationPriority>().toEqualTypeOf<
      "IMMEDIATE" | "SHORT_TERM" | "MEDIUM_TERM"
    >();
  });

  it("ExecutiveSeverityBreakdown counts every severity level", () => {
    expectTypeOf<ExecutiveSeverityBreakdown>().toEqualTypeOf<{
      CRITICAL: number;
      HIGH: number;
      MEDIUM: number;
      LOW: number;
    }>();
  });

  it("ExecutiveKeyPattern ties a narrative to one anomaly class", () => {
    expectTypeOf<ExecutiveKeyPattern>().toEqualTypeOf<{
      anomaly_type: AnomalyType;
      severity: AnomalySeverity;
      affected_columns: string[];
      anomaly_count: number;
      headline: string;
      narrative: string;
      financial_risk_impact: string;
    }>();
  });

  it("ExecutiveRemediationAction is a prioritized control action", () => {
    expectTypeOf<ExecutiveRemediationAction>().toEqualTypeOf<{
      priority: ExecutiveRemediationPriority;
      control_area: string;
      action: string;
    }>();
  });

  it("ExecutiveReportResponse is the reconciled synthesis of one job", () => {
    expectTypeOf<ExecutiveReportResponse>().toEqualTypeOf<{
      job_id: string;
      executive_summary: string;
      total_calculated_financial_exposure: number;
      exposure_currency: string;
      exposure_column: string | null;
      total_anomalies: number;
      severity_breakdown: ExecutiveSeverityBreakdown;
      key_patterns: ExecutiveKeyPattern[];
      priority_remediation_actions: ExecutiveRemediationAction[];
      model_name: string;
      is_fallback: boolean;
      generated_at: string;
      language: ProseLanguage;
    }>();
  });

  it("AuditExportSignedUrlResponse carries a signed download URL as JSON", () => {
    expectTypeOf<AuditExportSignedUrlResponse>().toEqualTypeOf<{
      download_url: string;
      expires_at: string;
      filename: string;
    }>();
  });
});
