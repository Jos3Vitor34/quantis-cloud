"""T010: audit Pydantic v2 schemas mirror `specs/openapi.yaml` 1:1 (DB-free)."""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from app.models import Anomaly, AuditJob
from app.schemas.audit import (
    AnomalyResponse,
    AuditExportSignedUrlResponse,
    AuditJobListResponse,
    AuditJobResponse,
    AuditMetadataSummary,
    AuditReportResponse,
    BenfordColumnAnalysis,
    BenfordDigitStat,
    ColumnProfile,
    ExecutiveKeyPattern,
    ExecutiveRemediationAction,
    ExecutiveReportResponse,
    ExecutiveSeverityBreakdown,
)

SPEC_PATH = Path(__file__).resolve().parents[3] / "specs" / "openapi.yaml"
COMPONENTS: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))["components"][
    "schemas"
]
PROSE_KEYS = frozenset({"title", "description", "example", "examples"})
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)

SCHEMAS: list[type[BaseModel]] = [
    AuditJobResponse,
    AuditJobListResponse,
    ColumnProfile,
    BenfordDigitStat,
    BenfordColumnAnalysis,
    AuditMetadataSummary,
    AnomalyResponse,
    AuditReportResponse,
    # Feature 003 (T007)
    ExecutiveSeverityBreakdown,
    ExecutiveKeyPattern,
    ExecutiveRemediationAction,
    ExecutiveReportResponse,
    # Feature 005 (T002)
    AuditExportSignedUrlResponse,
]


def _normalize(node: Any) -> Any:
    """Drop prose, reduce `$ref`s to the bare component name, sort `required`."""
    if isinstance(node, list):
        return [_normalize(item) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return {"$ref": node["$ref"].rsplit("/", 1)[-1]}
    normalized = {
        key: _normalize(value)
        for key, value in node.items()
        if key not in PROSE_KEYS or key == "properties"
    }
    if "required" in normalized:
        normalized["required"] = sorted(normalized["required"])
    return normalized


@pytest.mark.parametrize("model", SCHEMAS, ids=lambda model: model.__name__)
def test_schema_matches_the_openapi_component(model: type[BaseModel]) -> None:
    # As FastAPI documents a response: a field with a default is always in it.
    generated = model.model_json_schema(
        ref_template="#/components/schemas/{model}", mode="serialization"
    )
    generated.pop("$defs", None)

    assert _normalize(generated) == _normalize(COMPONENTS[model.__name__])


@pytest.mark.parametrize("model", SCHEMAS, ids=lambda model: model.__name__)
def test_schema_forbids_extra_fields_and_reads_attributes(model: type[BaseModel]) -> None:
    assert model.model_config.get("extra") == "forbid"
    assert model.model_config.get("from_attributes") is True


def _job(**overrides: Any) -> AuditJob:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "is_sample": False,
        "filename": "ledger.csv",
        "file_format": "CSV",
        "file_size_bytes": 2048,
        "status": "PENDING",
        "row_count": None,
        "column_count": None,
        "anomaly_count": 0,
        "metadata_summary": None,
        "error_message": None,
        "created_at": NOW,
        "updated_at": NOW,
        "completed_at": None,
        **overrides,
    }
    return AuditJob(**values)


def test_job_response_reads_an_orm_row_and_hides_metadata_summary() -> None:
    job = _job(metadata_summary={"sheet_name": None})

    dumped = AuditJobResponse.model_validate(job).model_dump(mode="json")

    assert dumped["id"] == str(job.id)
    assert dumped["status"] == "PENDING"
    assert dumped["completed_at"] is None
    assert "metadata_summary" not in dumped


def test_job_response_rejects_a_status_outside_the_enum() -> None:
    with pytest.raises(ValidationError):
        AuditJobResponse.model_validate(_job(status="QUEUED"))


def test_anomaly_response_reads_an_orm_row() -> None:
    anomaly = Anomaly(
        id=uuid.uuid4(),
        audit_job_id=uuid.uuid4(),
        anomaly_type="FORMULA_INJECTION",
        severity="CRITICAL",
        row_index=61,
        column_name="memo",
        observed_value='\'=HYPERLINK("http://x")',
        expected_or_threshold="No leading =, +, - or @",
        details={"trigger": "="},
        created_at=NOW,
    )

    dumped = AnomalyResponse.model_validate(anomaly).model_dump(mode="json")

    assert dumped["anomaly_type"] == "FORMULA_INJECTION"
    assert dumped["details"] == {"trigger": "="}


def _digit(digit: int) -> dict[str, Any]:
    return {
        "digit": digit,
        "observed_count": 3,
        "observed_ratio": 0.1,
        "expected_ratio": 0.1,
        "expected_count": 3.0,
    }


def test_report_parses_a_stored_metadata_summary() -> None:
    summary = {
        "sheet_name": None,
        "sanitized_headers": ["amount"],
        "key_columns_used": [],
        "total_detected_anomalies": 1500,
        "persisted_anomaly_count": 1000,
        "anomaly_counts_by_type": {"MISSING_VALUE": 1500},
        "anomaly_counts_by_severity": {"LOW": 1500},
        "columns": [
            {
                "name": "amount",
                "raw_name": " Amount ",
                "inferred_type": "NUMERIC",
                "non_null_count": 60,
                "missing_count": 3,
                "missing_ratio": 0.05,
                "unique_count": 58,
                "mean": 10.5,
                "median": 9.0,
                "std_dev": 2.0,
                "min_value": 1.0,
                "max_value": 98000.0,
                "iqr": 4.0,
                "mad": 1.5,
            }
        ],
        "benford_analyses": [
            {
                "column_name": "amount",
                "eligible": True,
                "sample_size": 60,
                "chi_square": 42.5993,
                "p_value": 0.000001,
                "critical_value": 15.507313,
                "conforms": False,
                "status": "VIOLATION",
                "digit_distribution": [_digit(d) for d in range(1, 10)],
            }
        ],
    }

    report = AuditReportResponse.model_validate(
        {
            "job": AuditJobResponse.model_validate(_job(status="COMPLETED")),
            "metadata_summary": summary,
            "anomalies": [],
            "total_anomalies": 0,
            "limit": 50,
            "offset": 0,
        }
    )

    assert report.metadata_summary is not None
    assert report.metadata_summary.benford_analyses[0].status == "VIOLATION"
    assert report.model_dump(mode="json")["metadata_summary"] == summary


def test_metadata_summary_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        AuditMetadataSummary.model_validate(
            {
                "sheet_name": None,
                "sanitized_headers": [],
                "key_columns_used": [],
                "total_detected_anomalies": 0,
                "persisted_anomaly_count": 0,
                "anomaly_counts_by_type": {},
                "anomaly_counts_by_severity": {},
                "columns": [],
                "benford_analyses": [],
                "unexpected": True,
            }
        )


# --- Feature 003: executive report schemas (T007) ---------------------------------------------


def _executive_report(**overrides: Any) -> dict[str, Any]:
    return {
        "job_id": str(uuid.uuid4()),
        "executive_summary": "Twelve findings; one CRITICAL formula payload needs action.",
        "total_calculated_financial_exposure": 18250.5,
        "exposure_currency": "USD",
        "exposure_column": "amount",
        "total_anomalies": 12,
        "severity_breakdown": {"CRITICAL": 1, "HIGH": 4, "MEDIUM": 3, "LOW": 4},
        "key_patterns": [
            {
                "anomaly_type": "FORMULA_INJECTION",
                "severity": "CRITICAL",
                "affected_columns": ["description"],
                "anomaly_count": 1,
                "headline": "Executable formula in a ledger cell",
                "narrative": "A DDE payload was neutralized before display.",
                "financial_risk_impact": "Workstation compromise on open.",
            }
        ],
        "priority_remediation_actions": [
            {
                "priority": "IMMEDIATE",
                "control_area": "Spreadsheet Formula Sanitization",
                "action": "Strip executable formulas at the export boundary.",
            }
        ],
        "model_name": "deterministic-fallback-v1",
        "is_fallback": True,
        "generated_at": "2026-11-06T12:00:00Z",
        **overrides,
    }


def test_executive_report_round_trips_a_cached_jsonb_payload() -> None:
    payload = _executive_report()

    report = ExecutiveReportResponse.model_validate(payload)

    assert report.severity_breakdown.CRITICAL == 1
    assert report.key_patterns[0].anomaly_type == "FORMULA_INJECTION"
    assert report.priority_remediation_actions[0].priority == "IMMEDIATE"
    dumped = report.model_dump(mode="json")
    assert dumped["job_id"] == payload["job_id"]
    assert dumped["generated_at"].startswith("2026-11-06T12:00:00")
    assert ExecutiveReportResponse.model_validate(dumped) == report


def test_executive_report_requires_exposure_column_but_allows_null() -> None:
    assert (
        ExecutiveReportResponse.model_validate(
            _executive_report(exposure_column=None)
        ).exposure_column
        is None
    )

    payload = _executive_report()
    del payload["exposure_column"]
    with pytest.raises(ValidationError, match="exposure_column"):
        ExecutiveReportResponse.model_validate(payload)


@pytest.mark.parametrize("priority", ["LONG_TERM", "immediate", ""])
def test_remediation_priority_is_limited_to_the_three_horizons(priority: str) -> None:
    with pytest.raises(ValidationError, match="priority"):
        ExecutiveRemediationAction.model_validate(
            {"priority": priority, "control_area": "AP Controls", "action": "Review approvals."}
        )


def test_key_pattern_rejects_an_unknown_anomaly_type() -> None:
    pattern = _executive_report()["key_patterns"][0]

    with pytest.raises(ValidationError, match="anomaly_type"):
        ExecutiveKeyPattern.model_validate({**pattern, "anomaly_type": "FRAUD"})


def test_severity_breakdown_requires_all_four_levels() -> None:
    with pytest.raises(ValidationError, match="LOW"):
        ExecutiveSeverityBreakdown.model_validate({"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0})


def test_executive_report_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError, match="unexpected"):
        ExecutiveReportResponse.model_validate(_executive_report(unexpected=True))


# --- Feature 005 (T002): the signed export URL served as JSON -------------------------------

SIGNED_URL = (
    "https://storage.googleapis.com/quantis-uploads/0f6c.export.xlsx"
    "?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Expires=900"
    "&response-content-disposition=attachment%3B%20filename%3D%22ledger_audit_report.xlsx%22"
    "&X-Goog-Signature=ab%2Fcd"
)


def test_signed_url_response_keeps_the_url_byte_for_byte_and_the_expiry_in_utc() -> None:
    response = AuditExportSignedUrlResponse(
        download_url=SIGNED_URL,
        expires_at=datetime(2026, 12, 7, 12, 15, tzinfo=UTC),
        filename="ledger_audit_report.xlsx",
    )

    assert response.model_dump(mode="json") == {
        "download_url": SIGNED_URL,
        "expires_at": "2026-12-07T12:15:00Z",
        "filename": "ledger_audit_report.xlsx",
    }


@pytest.mark.parametrize("filename", ["", "x" * 256])
def test_signed_url_response_bounds_the_filename(filename: str) -> None:
    with pytest.raises(ValidationError):
        AuditExportSignedUrlResponse(download_url=SIGNED_URL, expires_at=NOW, filename=filename)


def test_signed_url_response_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        AuditExportSignedUrlResponse.model_validate(
            {
                "download_url": SIGNED_URL,
                "expires_at": NOW,
                "filename": "a.xlsx",
                "location": SIGNED_URL,
            }
        )
