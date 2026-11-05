"""Audit API schemas; each mirrors the component of the same name in `specs/openapi.yaml`."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.models.anomaly import AnomalySeverity, AnomalyType
from app.models.audit_job import AuditFileFormat, AuditJobStatus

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
