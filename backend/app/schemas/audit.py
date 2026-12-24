"""Audit API schemas; each mirrors the component of the same name in `specs/openapi.yaml`."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.anomaly import AnomalySeverity, AnomalyType
from app.models.audit_job import AuditFileFormat, AuditJobStatus
from app.models.base import ProseLanguage

ColumnInferredType = Literal["NUMERIC", "CATEGORICAL", "DATETIME", "BOOLEAN", "EMPTY"]
BenfordStatus = Literal["CONFORMS", "VIOLATION", "INSUFFICIENT_SAMPLE_SIZE"]


class _AuditModel(BaseModel):
    # openapi.yaml marks every audit schema `additionalProperties: false`; ORM rows
    # (AuditJob, Anomaly) are read directly.
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class AuditJobResponse(_AuditModel):
    # metadata_summary is deliberately absent: it is served only by AuditReportResponse.
    id: uuid.UUID
    user_id: uuid.UUID | None
    is_sample: bool
    filename: str
    file_format: AuditFileFormat
    file_size_bytes: int
    status: AuditJobStatus
    row_count: int | None
    column_count: int | None
    anomaly_count: int
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class AuditJobListResponse(_AuditModel):
    items: list[AuditJobResponse]
    total: int


class ColumnProfile(_AuditModel):
    name: str
    raw_name: str
    inferred_type: ColumnInferredType
    non_null_count: int
    missing_count: int
    missing_ratio: float
    unique_count: int
    mean: float | None
    median: float | None
    std_dev: float | None
    min_value: float | None
    max_value: float | None
    iqr: float | None
    mad: float | None


class BenfordDigitStat(_AuditModel):
    digit: int
    observed_count: int
    observed_ratio: float
    expected_ratio: float
    expected_count: float


class BenfordColumnAnalysis(_AuditModel):
    column_name: str
    eligible: bool
    sample_size: int
    chi_square: float | None
    p_value: float | None
    critical_value: float
    conforms: bool | None
    status: BenfordStatus
    digit_distribution: list[BenfordDigitStat]


class AuditMetadataSummary(_AuditModel):
    sheet_name: str | None
    sanitized_headers: list[str]
    key_columns_used: list[str]
    total_detected_anomalies: int
    persisted_anomaly_count: int
    anomaly_counts_by_type: dict[str, int]
    anomaly_counts_by_severity: dict[str, int]
    columns: list[ColumnProfile]
    benford_analyses: list[BenfordColumnAnalysis]


class AnomalyResponse(_AuditModel):
    id: uuid.UUID
    audit_job_id: uuid.UUID
    anomaly_type: AnomalyType
    severity: AnomalySeverity
    row_index: int | None
    column_name: str | None
    observed_value: str
    expected_or_threshold: str
    details: dict[str, Any] | None
    created_at: datetime


class AuditReportResponse(_AuditModel):
    job: AuditJobResponse
    metadata_summary: AuditMetadataSummary | None
    anomalies: list[AnomalyResponse]
    total_anomalies: int
    limit: int
    offset: int


# --- Feature 003: executive financial report (GET /api/v1/audits/{job_id}/executive-report) ---
# No Field() bounds: openapi.yaml declares none, and the generated schemas must match it 1:1.

ExecutiveRemediationPriority = Literal["IMMEDIATE", "SHORT_TERM", "MEDIUM_TERM"]


class ExecutiveSeverityBreakdown(_AuditModel):
    CRITICAL: int
    HIGH: int
    MEDIUM: int
    LOW: int


class ExecutiveKeyPattern(_AuditModel):
    anomaly_type: AnomalyType
    severity: AnomalySeverity
    affected_columns: list[str]
    anomaly_count: int
    headline: str
    narrative: str
    financial_risk_impact: str


class ExecutiveRemediationAction(_AuditModel):
    priority: ExecutiveRemediationPriority
    control_area: str
    action: str


class ExecutiveReportResponse(_AuditModel):
    # A report always says its language; one saved before there were two has none, and is English.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    job_id: uuid.UUID
    executive_summary: str
    total_calculated_financial_exposure: float
    exposure_currency: str
    exposure_column: str | None
    total_anomalies: int
    severity_breakdown: ExecutiveSeverityBreakdown
    key_patterns: list[ExecutiveKeyPattern]
    priority_remediation_actions: list[ExecutiveRemediationAction]
    model_name: str
    is_fallback: bool
    generated_at: datetime
    language: ProseLanguage = "en"


class AuditExportSignedUrlResponse(_AuditModel):
    """`GET /audits/{job_id}/export` when storage signs a download URL (GCS, Feature 005)."""

    # A plain string, not `AnyUrl`: a signed URL must be returned byte for byte, and `AnyUrl`
    # would also add `minLength` to the schema the spec defines.
    download_url: Annotated[str, Field(json_schema_extra={"format": "uri"})]
    expires_at: datetime
    filename: Annotated[str, Field(min_length=1, max_length=255)]
