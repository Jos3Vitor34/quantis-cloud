"""T007/T008: `audit_jobs` and `anomalies` table definitions match data-model.md (DB-free)."""

from typing import Any

import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UnaryExpression,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.models import Anomaly, AuditJob, Base


def _table(name: str) -> Table:
    return Base.metadata.tables[name]


def _is_timestamptz(column: Column[Any]) -> bool:
    return isinstance(column.type, DateTime) and column.type.timezone


def _index(table: Table, name: str) -> Index:
    [index] = [index for index in table.indexes if index.name == name]
    return index


def _check_sql(table: Table) -> dict[str, str]:
    return {
        str(constraint.name): str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }


def _single_fk(column: Column[Any]) -> ForeignKey:
    [fk] = list(column.foreign_keys)
    return fk


# --- AuditJob (T007) -----------------------------------------------------------------------


def test_audit_job_is_exported_and_maps_audit_jobs() -> None:
    assert AuditJob.__tablename__ == "audit_jobs"


def test_audit_job_columns_match_data_model() -> None:
    table = _table("audit_jobs")
    c = table.c

    assert isinstance(c.id.type, Uuid)
    assert c.id.primary_key is True
    assert table.primary_key.name == "pk_audit_jobs"
    assert isinstance(c.user_id.type, Uuid)
    assert c.user_id.nullable is True
    assert isinstance(c.is_sample.type, Boolean)
    assert c.is_sample.nullable is False
    assert c.is_sample.server_default is not None
    assert isinstance(c.filename.type, String)
    assert c.filename.type.length == 255
    assert c.filename.nullable is False
    assert isinstance(c.file_format.type, String)
    assert c.file_format.type.length == 16
    assert c.file_format.nullable is False
    assert isinstance(c.file_size_bytes.type, BigInteger)
    assert c.file_size_bytes.nullable is False
    assert isinstance(c.status.type, String)
    assert c.status.type.length == 32
    assert c.status.nullable is False
    assert c.status.server_default is not None
    for name in ("row_count", "column_count"):
        assert isinstance(c[name].type, Integer)
        assert c[name].nullable is True
    assert isinstance(c.anomaly_count.type, Integer)
    assert c.anomaly_count.nullable is False
    assert c.anomaly_count.server_default is not None
    assert isinstance(c.metadata_summary.type, JSONB)
    assert c.metadata_summary.nullable is True
    assert isinstance(c.key_columns.type, JSONB)
    assert c.key_columns.nullable is True
    assert c.key_columns.server_default is None
    assert isinstance(c.error_message.type, Text)
    assert c.error_message.nullable is True
    for name in ("created_at", "updated_at"):
        assert _is_timestamptz(c[name])
        assert c[name].nullable is False
    assert _is_timestamptz(c.completed_at)
    assert c.completed_at.nullable is True


def test_audit_job_feature_003_columns_match_data_model() -> None:
    c = _table("audit_jobs").c

    assert isinstance(c.executive_report.type, JSONB)
    # An absent report is SQL NULL, not the JSON value `null`.
    assert c.executive_report.type.none_as_null is True
    assert _is_timestamptz(c.executive_report_generated_at)
    assert isinstance(c.export_storage_key.type, String)
    assert c.export_storage_key.type.length == 512
    for name in ("executive_report", "executive_report_generated_at", "export_storage_key"):
        assert c[name].nullable is True, name
        assert c[name].server_default is None, name
        assert getattr(c[name].default, "arg", None) is None, name


def test_audit_job_feature_003_columns_start_empty() -> None:
    job = AuditJob(filename="ledger.csv", file_format="CSV", file_size_bytes=10)

    assert job.executive_report is None
    assert job.executive_report_generated_at is None
    assert job.export_storage_key is None


def test_audit_job_user_fk_cascades_on_delete() -> None:
    fk = _single_fk(_table("audit_jobs").c.user_id)

    assert fk.target_fullname == "users.id"
    assert fk.ondelete == "CASCADE"


def test_audit_job_single_column_indexes() -> None:
    table = _table("audit_jobs")

    for name, column in (
        ("ix_audit_jobs_user_id", "user_id"),
        ("ix_audit_jobs_is_sample", "is_sample"),
        ("ix_audit_jobs_status", "status"),
    ):
        index = _index(table, name)
        assert [col.name for col in index.columns] == [column]
        assert index.unique is False


def test_audit_job_tenant_listing_index_orders_created_at_descending() -> None:
    index = _index(_table("audit_jobs"), "ix_audit_jobs_user_created_at")
    user_id, created_at = index.expressions

    assert getattr(user_id, "name", None) == "user_id"
    assert isinstance(created_at, UnaryExpression)
    assert str(created_at) == "audit_jobs.created_at DESC"


def test_audit_job_python_side_defaults() -> None:
    c = _table("audit_jobs").c

    for name, value in (("is_sample", False), ("status", "PENDING"), ("anomaly_count", 0)):
        assert c[name].default is not None
        assert getattr(c[name].default, "arg", None) == value
    assert c.id.default is not None


@pytest.mark.parametrize(
    ("constraint", "fragments"),
    [
        ("ck_audit_jobs_file_format", ["'CSV'", "'XLSX'"]),
        ("ck_audit_jobs_status", ["'PENDING'", "'PROCESSING'", "'COMPLETED'", "'FAILED'"]),
        ("ck_audit_jobs_file_size_bytes_positive", ["file_size_bytes > 0"]),
        ("ck_audit_jobs_row_count_non_negative", ["row_count >= 0"]),
        ("ck_audit_jobs_column_count_non_negative", ["column_count >= 0"]),
        ("ck_audit_jobs_anomaly_count_non_negative", ["anomaly_count >= 0"]),
        ("ck_audit_jobs_sample_ownership", ["is_sample", "user_id IS NULL"]),
    ],
)
def test_audit_job_check_constraints(constraint: str, fragments: list[str]) -> None:
    checks = _check_sql(_table("audit_jobs"))

    assert constraint in checks
    for fragment in fragments:
        assert fragment in checks[constraint]


# --- Anomaly (T008) ------------------------------------------------------------------------


def test_anomaly_is_exported_and_maps_anomalies() -> None:
    assert Anomaly.__tablename__ == "anomalies"


def test_anomaly_columns_match_data_model() -> None:
    table = _table("anomalies")
    c = table.c

    assert isinstance(c.id.type, Uuid)
    assert c.id.primary_key is True
    assert c.id.default is not None
    assert table.primary_key.name == "pk_anomalies"
    assert isinstance(c.audit_job_id.type, Uuid)
    assert c.audit_job_id.nullable is False
    assert isinstance(c.anomaly_type.type, String)
    assert c.anomaly_type.type.length == 32
    assert c.anomaly_type.nullable is False
    assert isinstance(c.severity.type, String)
    assert c.severity.type.length == 16
    assert c.severity.nullable is False
    assert isinstance(c.row_index.type, Integer)
    assert c.row_index.nullable is True
    assert isinstance(c.column_name.type, String)
    assert c.column_name.type.length == 255
    assert c.column_name.nullable is True
    for name in ("observed_value", "expected_or_threshold"):
        assert isinstance(c[name].type, Text)
        assert c[name].nullable is False
    assert isinstance(c.details.type, JSONB)
    assert c.details.nullable is True
    assert _is_timestamptz(c.created_at)
    assert c.created_at.nullable is False
    assert "updated_at" not in c


def test_anomaly_job_fk_cascades_on_delete() -> None:
    fk = _single_fk(_table("anomalies").c.audit_job_id)

    assert fk.target_fullname == "audit_jobs.id"
    assert fk.ondelete == "CASCADE"


def test_anomaly_indexes() -> None:
    table = _table("anomalies")

    job_index = _index(table, "ix_anomalies_audit_job_id")
    assert [col.name for col in job_index.columns] == ["audit_job_id"]
    filter_index = _index(table, "ix_anomalies_job_type_severity")
    assert [col.name for col in filter_index.columns] == [
        "audit_job_id",
        "anomaly_type",
        "severity",
    ]


@pytest.mark.parametrize(
    ("constraint", "fragments"),
    [
        (
            "ck_anomalies_anomaly_type",
            [
                "'BENFORD_VIOLATION'",
                "'OUTLIER_IQR'",
                "'OUTLIER_MODIFIED_ZSCORE'",
                "'DUPLICATE_EXACT'",
                "'DUPLICATE_PARTIAL'",
                "'FORMULA_INJECTION'",
                "'MISSING_VALUE'",
            ],
        ),
        ("ck_anomalies_severity", ["'LOW'", "'MEDIUM'", "'HIGH'", "'CRITICAL'"]),
        ("ck_anomalies_row_index_positive", ["row_index >= 1"]),
    ],
)
def test_anomaly_check_constraints(constraint: str, fragments: list[str]) -> None:
    checks = _check_sql(_table("anomalies"))

    assert constraint in checks
    for fragment in fragments:
        assert fragment in checks[constraint]
