"""Table definitions match the data models (DB-free).

Feature 002 T007/T008: `audit_jobs` and `anomalies`. Feature 004 T005:
`transaction_batch_evaluations` and `flagged_transaction_anomalies`.
"""

from typing import Any

import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UnaryExpression,
    Uuid,
    inspect,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.models import (
    Anomaly,
    AuditJob,
    Base,
    FlaggedTransactionAnomaly,
    TransactionBatchEvaluation,
)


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


def test_audit_job_row_index_basis_is_the_old_numbering_unless_written() -> None:
    # An API revision that knows nothing of the column creates the job; the worker that finishes it
    # says which numbering its findings have.
    column = _table("audit_jobs").c["row_index_basis"]

    assert isinstance(column.type, String)
    assert column.type.length == 16
    assert column.nullable is False
    assert getattr(column.default, "arg", None) == "DATA_ROW"
    assert str(getattr(column.server_default, "arg", None)) == "'DATA_ROW'"


def test_a_portuguese_report_has_its_own_column_read_only_on_request() -> None:
    column = _table("audit_jobs").c["executive_report_pt_br"]

    assert isinstance(column.type, JSONB)
    assert column.type.none_as_null is True
    assert column.nullable is True
    assert column.server_default is None
    assert AuditJob(filename="a.csv").executive_report_pt_br is None
    # No query loads it by accident: it is large, and only one endpoint reads it.
    assert inspect(AuditJob).column_attrs["executive_report_pt_br"].deferred is True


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
        ("ck_audit_jobs_row_index_basis", ["'DATA_ROW'", "'PHYSICAL'"]),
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


# --- Feature 004: TransactionBatchEvaluation / FlaggedTransactionAnomaly (T005) ---------------

BATCHES = "transaction_batch_evaluations"
FLAGGED = "flagged_transaction_anomalies"
# PostgreSQL truncates identifiers past 63 bytes, which would detach the names from the models.
POSTGRES_MAX_IDENTIFIER_LENGTH = 63


def _default_arg(column: Column[Any]) -> Any:
    return getattr(column.default, "arg", None)


def test_batch_models_are_exported_and_map_their_tables() -> None:
    assert TransactionBatchEvaluation.__tablename__ == BATCHES
    assert FlaggedTransactionAnomaly.__tablename__ == FLAGGED


def test_batch_evaluation_columns_match_data_model() -> None:
    table = _table(BATCHES)
    c = table.c

    assert isinstance(c.id.type, Uuid)
    assert c.id.primary_key is True
    assert c.id.default is not None
    assert table.primary_key.name == "pk_transaction_batch_evaluations"
    assert isinstance(c.user_id.type, Uuid)
    assert c.user_id.nullable is True
    assert isinstance(c.is_sample.type, Boolean)
    assert isinstance(c.is_fallback.type, Boolean)
    for name, length in (
        ("batch_name", 255),
        ("status", 32),
        ("evaluation_mode", 32),
        ("model_name", 128),
        ("currency", 8),
        ("risk_tier", 32),
        ("language", 8),
    ):
        column_type = c[name].type
        assert isinstance(column_type, String), name
        assert column_type.length == length, name
        assert c[name].nullable is False, name
    for name in ("total_transactions", "anomaly_count"):
        assert isinstance(c[name].type, Integer), name
        assert c[name].nullable is False, name
    for name in ("total_monetary_volume", "total_anomalous_exposure", "batch_risk_score"):
        assert isinstance(c[name].type, Float), name
        assert c[name].nullable is False, name
    assert isinstance(c.summary_narrative.type, Text)
    assert c.summary_narrative.nullable is False
    assert isinstance(c.storage_key.type, String)
    assert c.storage_key.type.length == 512
    assert isinstance(c.error_message.type, Text)
    for name in ("storage_key", "error_message", "completed_at"):
        assert c[name].nullable is True, name
        assert c[name].server_default is None, name
        assert _default_arg(c[name]) is None, name
    for name in ("created_at", "updated_at"):
        assert _is_timestamptz(c[name])
        assert c[name].nullable is False
    assert _is_timestamptz(c.completed_at)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("is_sample", False),
        ("status", "COMPLETED"),
        ("evaluation_mode", "DETERMINISTIC_FALLBACK"),
        ("is_fallback", True),
        ("model_name", "deterministic-fallback-v1"),
        ("currency", "USD"),
        ("total_monetary_volume", 0.0),
        ("total_anomalous_exposure", 0.0),
        ("batch_risk_score", 0.0),
        ("risk_tier", "LOW"),
        ("anomaly_count", 0),
        ("summary_narrative", ""),
        ("language", "en"),
    ],
)
def test_batch_evaluation_defaults_match_data_model(column: str, value: object) -> None:
    c = _table(BATCHES).c

    assert c[column].default is not None
    assert _default_arg(c[column]) == value
    assert type(_default_arg(c[column])) is type(value)
    # Inserts that bypass the ORM (the demo sample seed) get the same value.
    assert c[column].server_default is not None


@pytest.mark.parametrize("column", ["batch_name", "total_transactions"])
def test_batch_evaluation_required_columns_have_no_default(column: str) -> None:
    c = _table(BATCHES).c

    assert c[column].default is None
    assert c[column].server_default is None


def test_batch_evaluation_user_fk_cascades_on_delete() -> None:
    fk = _single_fk(_table(BATCHES).c.user_id)

    assert fk.target_fullname == "users.id"
    assert fk.ondelete == "CASCADE"


def test_batch_evaluation_single_column_indexes() -> None:
    table = _table(BATCHES)

    for name, column in (
        ("ix_transaction_batch_evaluations_user_id", "user_id"),
        ("ix_transaction_batch_evaluations_is_sample", "is_sample"),
        ("ix_transaction_batch_evaluations_status", "status"),
    ):
        index = _index(table, name)
        assert [col.name for col in index.columns] == [column]
        assert index.unique is False


def test_batch_evaluation_tenant_listing_index_orders_created_at_descending() -> None:
    index = _index(_table(BATCHES), "ix_batch_evaluations_user_created_at")
    user_id, created_at = index.expressions

    assert getattr(user_id, "name", None) == "user_id"
    assert isinstance(created_at, UnaryExpression)
    assert str(created_at) == "transaction_batch_evaluations.created_at DESC"


@pytest.mark.parametrize(
    ("constraint", "fragments"),
    [
        ("status", ["status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED')"]),
        ("evaluation_mode", ["evaluation_mode IN ('INTELLIGENT', 'DETERMINISTIC_FALLBACK')"]),
        ("risk_tier", ["risk_tier IN ('LOW', 'MODERATE', 'ELEVATED', 'CRITICAL')"]),
        (
            "total_transactions_bounds",
            ["total_transactions >= 1 AND total_transactions <= 1000"],
        ),
        ("monetary_volume_non_negative", ["total_monetary_volume >= 0.0"]),
        ("exposure_non_negative", ["total_anomalous_exposure >= 0.0"]),
        (
            "batch_risk_score_bounds",
            ["batch_risk_score >= 0.0 AND batch_risk_score <= 100.0"],
        ),
        ("anomaly_count_non_negative", ["anomaly_count >= 0"]),
        ("language", ["language IN ('en', 'pt-BR')"]),
        (
            "sample_ownership",
            ["(is_sample AND user_id IS NULL) OR (NOT is_sample AND user_id IS NOT NULL)"],
        ),
    ],
)
def test_batch_evaluation_check_constraints(constraint: str, fragments: list[str]) -> None:
    checks = _check_sql(_table(BATCHES))
    name = f"ck_transaction_batch_evaluations_{constraint}"

    assert name in checks
    for fragment in fragments:
        assert fragment in checks[name]


def test_batch_evaluation_has_exactly_the_data_model_check_constraints() -> None:
    assert len(_check_sql(_table(BATCHES))) == 10


def test_flagged_anomaly_columns_match_data_model() -> None:
    table = _table(FLAGGED)
    c = table.c

    assert isinstance(c.id.type, Uuid)
    assert c.id.primary_key is True
    assert c.id.default is not None
    assert table.primary_key.name == "pk_flagged_transaction_anomalies"
    assert isinstance(c.batch_evaluation_id.type, Uuid)
    for name, length in (
        ("transaction_id", 128),
        ("anomaly_category", 64),
        ("severity", 16),
        ("counterparty", 255),
        ("transaction_timestamp", 64),
    ):
        column_type = c[name].type
        assert isinstance(column_type, String), name
        assert column_type.length == length, name
    assert isinstance(c.row_index.type, Integer)
    for name in ("confidence_score", "amount"):
        assert isinstance(c[name].type, Float), name
    assert isinstance(c.audit_flags.type, JSONB)
    assert isinstance(c.explanation.type, Text)
    assert _is_timestamptz(c.created_at)
    assert "updated_at" not in c
    for column in c:
        assert column.nullable is False, column.name
    for name in (
        "batch_evaluation_id",
        "transaction_id",
        "row_index",
        "anomaly_category",
        "severity",
        "confidence_score",
        "amount",
        "counterparty",
        "transaction_timestamp",
        "explanation",
    ):
        assert c[name].default is None, name
        assert c[name].server_default is None, name


def test_flagged_anomaly_audit_flags_default_to_a_fresh_empty_list() -> None:
    column = _table(FLAGGED).c.audit_flags

    assert column.default is not None
    assert column.default.is_callable is True
    assert _default_arg(column)(None) == []
    assert column.server_default is not None


def test_flagged_anomaly_batch_fk_cascades_on_delete() -> None:
    fk = _single_fk(_table(FLAGGED).c.batch_evaluation_id)

    assert fk.target_fullname == "transaction_batch_evaluations.id"
    assert fk.ondelete == "CASCADE"


def test_flagged_anomaly_indexes() -> None:
    table = _table(FLAGGED)

    parent_index = _index(table, "ix_flagged_transaction_anomalies_batch_evaluation_id")
    assert [col.name for col in parent_index.columns] == ["batch_evaluation_id"]
    severity_index = _index(table, "ix_flagged_tx_batch_severity")
    assert [col.name for col in severity_index.columns] == [
        "batch_evaluation_id",
        "severity",
        "row_index",
    ]


@pytest.mark.parametrize(
    ("constraint", "fragments"),
    [
        (
            "anomaly_category",
            [
                "anomaly_category IN ('AMOUNT_OUTLIER', 'DUPLICATE_TRANSACTION', "
                "'ROUND_NUMBER_SPIKE', 'THRESHOLD_SPLITTING', "
                "'SUSPICIOUS_DESCRIPTION_OR_INJECTION')"
            ],
        ),
        ("severity", ["severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')"]),
        ("confidence_score_bounds", ["confidence_score >= 0.0 AND confidence_score <= 1.0"]),
        ("row_index_positive", ["row_index >= 1"]),
    ],
)
def test_flagged_anomaly_check_constraints(constraint: str, fragments: list[str]) -> None:
    checks = _check_sql(_table(FLAGGED))
    name = f"ck_flagged_transaction_anomalies_{constraint}"

    assert name in checks
    for fragment in fragments:
        assert fragment in checks[name]


def test_flagged_anomaly_has_exactly_the_data_model_check_constraints() -> None:
    assert len(_check_sql(_table(FLAGGED))) == 4


@pytest.mark.parametrize("table_name", [BATCHES, FLAGGED])
def test_batch_table_identifiers_fit_postgresql(table_name: str) -> None:
    table = _table(table_name)
    names = [str(constraint.name) for constraint in table.constraints]
    names += [str(index.name) for index in table.indexes]

    assert names
    for name in names:
        assert len(name) <= POSTGRES_MAX_IDENTIFIER_LENGTH, name


def test_batch_evaluation_owns_its_flagged_anomalies() -> None:
    relationship = inspect(TransactionBatchEvaluation).relationships["anomalies"]

    assert relationship.mapper.class_ is FlaggedTransactionAnomaly
    assert relationship.uselist is True
    assert relationship.cascade.delete_orphan is True
    # ON DELETE CASCADE removes unloaded children; the ORM must not load them to delete them.
    assert relationship.passive_deletes is True


def test_a_new_batch_evaluation_collects_anomalies_in_memory() -> None:
    batch = TransactionBatchEvaluation(batch_name="Q4 wires", total_transactions=2)
    anomaly = FlaggedTransactionAnomaly(
        transaction_id="TXN-001",
        row_index=1,
        anomaly_category="AMOUNT_OUTLIER",
        severity="HIGH",
        confidence_score=0.85,
        amount=85000.0,
        counterparty="Offshore Advisory Ltd",
        transaction_timestamp="2026-10-15T10:00:00Z",
        audit_flags=["STATISTICAL_AMOUNT_OUTLIER"],
        explanation="The amount is far above the rest of the batch.",
    )

    batch.anomalies.append(anomaly)

    assert batch.anomalies == [anomaly]
    assert batch.storage_key is None
    assert batch.completed_at is None


def test_batch_evaluation_loads_its_anomalies_in_row_order() -> None:
    relationship = inspect(TransactionBatchEvaluation).relationships["anomalies"]

    assert relationship.order_by is not False
    assert [column.name for column in relationship.order_by] == ["row_index"]
    assert all(column.table.name == FLAGGED for column in relationship.order_by)
