"""Feature 004 T007: batch schemas mirror `specs/openapi.yaml` 1:1 (DB-free)."""

import math
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from app.models import FlaggedTransactionAnomaly, TransactionBatchEvaluation
from app.schemas.batch import (
    FlaggedTransactionAnomalyResponse,
    HealthResponse,
    TransactionBatchCreateRequest,
    TransactionBatchEvaluationListResponse,
    TransactionBatchEvaluationResponse,
    TransactionBatchEvaluationSummaryResponse,
    TransactionItemInput,
    clamp_batch_risk_score,
    clamp_confidence_score,
)
from tests.contract.openapi_helpers import normalize_schema

SPEC_PATH = Path(__file__).resolve().parents[3] / "specs" / "openapi.yaml"
COMPONENTS: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))["components"][
    "schemas"
]
NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)

SchemaMode = Literal["validation", "serialization"]
# Requests are compared as FastAPI documents them: inputs in validation mode, outputs in
# serialization mode (where a field with a default is always present, so it is required).
REQUEST_SCHEMAS: list[type[BaseModel]] = [TransactionItemInput, TransactionBatchCreateRequest]
RESPONSE_SCHEMAS: list[type[BaseModel]] = [
    HealthResponse,
    FlaggedTransactionAnomalyResponse,
    TransactionBatchEvaluationSummaryResponse,
    TransactionBatchEvaluationResponse,
    TransactionBatchEvaluationListResponse,
]
SCHEMA_MODES: list[tuple[type[BaseModel], SchemaMode]] = [
    *((model, "validation") for model in REQUEST_SCHEMAS),
    *((model, "serialization") for model in RESPONSE_SCHEMAS),
]
ORM_SCHEMAS = [
    FlaggedTransactionAnomalyResponse,
    TransactionBatchEvaluationSummaryResponse,
    TransactionBatchEvaluationResponse,
    TransactionBatchEvaluationListResponse,
]


@pytest.mark.parametrize(
    ("model", "mode"), SCHEMA_MODES, ids=lambda value: getattr(value, "__name__", value)
)
def test_schema_matches_the_openapi_component(model: type[BaseModel], mode: SchemaMode) -> None:
    generated = model.model_json_schema(ref_template="#/components/schemas/{model}", mode=mode)
    generated.pop("$defs", None)

    assert normalize_schema(generated, {}) == normalize_schema(COMPONENTS[model.__name__], {})


def test_the_seven_feature_004_component_schemas_are_all_covered() -> None:
    assert len({model.__name__ for model, _ in SCHEMA_MODES}) == 7
    assert {model.__name__ for model, _ in SCHEMA_MODES} <= set(COMPONENTS)


@pytest.mark.parametrize(
    "model", [*REQUEST_SCHEMAS, *RESPONSE_SCHEMAS], ids=lambda model: model.__name__
)
def test_schema_forbids_extra_fields(model: type[BaseModel]) -> None:
    assert model.model_config.get("extra") == "forbid"


@pytest.mark.parametrize("model", ORM_SCHEMAS, ids=lambda model: model.__name__)
def test_response_schemas_read_orm_attributes(model: type[BaseModel]) -> None:
    assert model.model_config.get("from_attributes") is True


# --- HealthResponse ---------------------------------------------------------------------------


def test_health_response_defaults_describe_the_api_service() -> None:
    assert HealthResponse(environment="local").model_dump() == {
        "status": "ok",
        "service": "quantis-api",
        "environment": "local",
        "version": "0.1.0",
    }


@pytest.mark.parametrize("environment", ["local", "staging", "production"])
def test_health_response_accepts_every_runtime_environment(environment: str) -> None:
    assert HealthResponse.model_validate({"environment": environment}).environment == environment


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"environment": "development"},
        {"environment": "local", "status": "degraded"},
        {"environment": "local", "database": "ok"},
    ],
    ids=["no-environment", "unknown-environment", "status-not-ok", "extra-key"],
)
def test_health_response_rejects_anything_outside_the_contract(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        HealthResponse.model_validate(payload)


# --- TransactionItemInput ---------------------------------------------------------------------


def _item(**overrides: Any) -> dict[str, Any]:
    return {
        "transaction_id": "TXN-2026-0042",
        "timestamp": "2026-10-15T14:22:00Z",
        "amount": 48500.0,
        "counterparty": "Apex Global Consulting LLC",
        **overrides,
    }


def test_transaction_item_keeps_its_fields_and_defaults_the_optional_ones_to_none() -> None:
    item = TransactionItemInput.model_validate(_item())

    assert item.model_dump() == {**_item(), "category": None, "description": None}


def test_transaction_item_accepts_the_optional_fields_and_negative_amounts() -> None:
    item = TransactionItemInput.model_validate(
        _item(amount=-125.5, category="Refunds", description="Reversal of TXN-0041")
    )

    assert (item.amount, item.category, item.description) == (
        -125.5,
        "Refunds",
        "Reversal of TXN-0041",
    )


@pytest.mark.parametrize("field", ["transaction_id", "timestamp", "counterparty"])
def test_transaction_item_trims_its_required_strings(field: str) -> None:
    value = _item()[field]

    item = TransactionItemInput.model_validate(_item(**{field: f"  {value}\t"}))

    assert getattr(item, field) == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("transaction_id", ""),
        ("transaction_id", "   "),
        ("transaction_id", "T" * 129),
        ("timestamp", "202"),
        ("timestamp", "  202  "),
        ("timestamp", "2" * 65),
        ("counterparty", ""),
        ("counterparty", " \t "),
        ("counterparty", "C" * 256),
        ("category", "G" * 129),
        ("description", "D" * 501),
        ("amount", math.inf),
        ("amount", -math.inf),
        ("amount", math.nan),
        ("amount", "not-a-number"),
        ("amount", None),
    ],
)
def test_transaction_item_rejects_out_of_contract_values(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        TransactionItemInput.model_validate(_item(**{field: value}))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("transaction_id", "T" * 128),
        ("timestamp", "2026"),
        ("timestamp", "2" * 64),
        ("counterparty", "C" * 255),
        ("category", "G" * 128),
        ("description", "D" * 500),
        ("amount", 0.0),
    ],
)
def test_transaction_item_accepts_the_contract_bounds(field: str, value: object) -> None:
    assert getattr(TransactionItemInput.model_validate(_item(**{field: value})), field) == value


def test_transaction_item_length_limits_apply_after_trimming() -> None:
    item = TransactionItemInput.model_validate(_item(transaction_id=f" {'T' * 128} "))

    assert item.transaction_id == "T" * 128


@pytest.mark.parametrize("field", ["transaction_id", "timestamp", "amount", "counterparty"])
def test_transaction_item_requires_its_four_core_fields(field: str) -> None:
    payload = _item()
    del payload[field]

    with pytest.raises(ValidationError, match=field):
        TransactionItemInput.model_validate(payload)


def test_transaction_item_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError, match="approved_by"):
        TransactionItemInput.model_validate(_item(approved_by="cfo"))


# --- TransactionBatchCreateRequest ------------------------------------------------------------


def _request(**overrides: Any) -> dict[str, Any]:
    return {
        "batch_name": "Q4_2026_Wire_Disbursements_Batch",
        "transactions": [_item()],
        **overrides,
    }


def test_batch_request_defaults_to_a_synchronous_usd_evaluation() -> None:
    request = TransactionBatchCreateRequest.model_validate(_request())

    assert request.currency == "USD"
    assert request.sync is True
    assert [item.transaction_id for item in request.transactions] == ["TXN-2026-0042"]


def test_batch_request_trims_the_batch_name() -> None:
    request = TransactionBatchCreateRequest.model_validate(_request(batch_name="  Q4 wires  "))

    assert request.batch_name == "Q4 wires"


def test_batch_request_is_english_unless_it_asks_for_portuguese() -> None:
    assert TransactionBatchCreateRequest.model_validate(_request()).language == "en"
    portuguese = TransactionBatchCreateRequest.model_validate(_request(language="pt-BR"))
    assert portuguese.language == "pt-BR"


@pytest.mark.parametrize("language", ["fr", "pt", "PT-BR", "", None])
def test_batch_request_rejects_an_unknown_language(language: str | None) -> None:
    with pytest.raises(ValidationError, match="language"):
        TransactionBatchCreateRequest.model_validate(_request(language=language))


@pytest.mark.parametrize("currency", ["EUR", "GBP", "BRL", "USDT", "ABCDEFGH"])
def test_batch_request_accepts_uppercase_currency_codes(currency: str) -> None:
    assert (
        TransactionBatchCreateRequest.model_validate(_request(currency=currency)).currency
        == currency
    )


@pytest.mark.parametrize("currency", ["usd", "US", "ABCDEFGHI", "US$", "U SD", "", "EUR\n"])
def test_batch_request_rejects_malformed_currency_codes(currency: str) -> None:
    with pytest.raises(ValidationError, match="currency"):
        TransactionBatchCreateRequest.model_validate(_request(currency=currency))


@pytest.mark.parametrize("batch_name", ["", "   ", "B" * 256])
def test_batch_request_rejects_a_blank_or_overlong_batch_name(batch_name: str) -> None:
    with pytest.raises(ValidationError, match="batch_name"):
        TransactionBatchCreateRequest.model_validate(_request(batch_name=batch_name))


def test_batch_request_rejects_an_empty_batch() -> None:
    with pytest.raises(ValidationError, match="transactions"):
        TransactionBatchCreateRequest.model_validate(_request(transactions=[]))


def test_batch_request_accepts_one_thousand_transactions_and_rejects_one_more() -> None:
    items = [_item(transaction_id=f"TXN-{index:04d}") for index in range(1001)]

    accepted = TransactionBatchCreateRequest.model_validate(_request(transactions=items[:1000]))

    assert len(accepted.transactions) == 1000
    with pytest.raises(ValidationError, match="transactions"):
        TransactionBatchCreateRequest.model_validate(_request(transactions=items))


def test_batch_request_reports_the_position_of_a_malformed_transaction() -> None:
    with pytest.raises(ValidationError) as raised:
        TransactionBatchCreateRequest.model_validate(
            _request(transactions=[_item(), _item(counterparty="")])
        )

    assert raised.value.errors()[0]["loc"] == ("transactions", 1, "counterparty")


@pytest.mark.parametrize("field", ["batch_name", "transactions"])
def test_batch_request_requires_a_name_and_transactions(field: str) -> None:
    payload = _request()
    del payload[field]

    with pytest.raises(ValidationError, match=field):
        TransactionBatchCreateRequest.model_validate(payload)


def test_batch_request_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError, match="priority"):
        TransactionBatchCreateRequest.model_validate(_request(priority="high"))


# --- Response schemas -------------------------------------------------------------------------


def _flagged(batch_id: uuid.UUID, **overrides: Any) -> FlaggedTransactionAnomaly:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "batch_evaluation_id": batch_id,
        "transaction_id": "TXN-005",
        "row_index": 5,
        "anomaly_category": "AMOUNT_OUTLIER",
        "severity": "HIGH",
        "confidence_score": 0.85,
        "amount": 85000.0,
        "counterparty": "Offshore Advisory Ltd",
        "transaction_timestamp": "2026-10-15T10:00:00Z",
        "audit_flags": ["STATISTICAL_AMOUNT_OUTLIER"],
        "explanation": "The amount is far above the rest of the batch.",
        "created_at": NOW,
        **overrides,
    }
    return FlaggedTransactionAnomaly(**values)


def _batch(**overrides: Any) -> TransactionBatchEvaluation:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "is_sample": False,
        "batch_name": "Q4_2026_Wire_Disbursements_Batch",
        "status": "COMPLETED",
        "evaluation_mode": "DETERMINISTIC_FALLBACK",
        "is_fallback": True,
        "model_name": "deterministic-fallback-v1",
        "currency": "USD",
        "language": "en",
        "total_transactions": 6,
        "total_monetary_volume": 171805.0,
        "total_anomalous_exposure": 170000.0,
        "batch_risk_score": 64.74,
        "risk_tier": "ELEVATED",
        "anomaly_count": 1,
        "summary_narrative": "One high-severity outlier dominates the batch.",
        "storage_key": None,
        "error_message": None,
        "created_at": NOW,
        "updated_at": NOW,
        "completed_at": NOW,
        **overrides,
    }
    return TransactionBatchEvaluation(**values)


def test_flagged_anomaly_response_is_built_from_the_orm_row() -> None:
    batch_id = uuid.uuid4()

    dumped = FlaggedTransactionAnomalyResponse.model_validate(_flagged(batch_id)).model_dump(
        mode="json"
    )

    assert dumped["batch_evaluation_id"] == str(batch_id)
    assert dumped["audit_flags"] == ["STATISTICAL_AMOUNT_OUTLIER"]
    assert dumped["confidence_score"] == 0.85
    assert dumped["created_at"].startswith("2026-11-11T12:00:00")
    assert set(dumped) == set(COMPONENTS["FlaggedTransactionAnomalyResponse"]["properties"])


@pytest.mark.parametrize("confidence_score", [-0.0001, 1.0001])
def test_flagged_anomaly_response_refuses_an_unclamped_confidence_score(
    confidence_score: float,
) -> None:
    with pytest.raises(ValidationError, match="confidence_score"):
        FlaggedTransactionAnomalyResponse.model_validate(
            _flagged(uuid.uuid4(), confidence_score=confidence_score)
        )


@pytest.mark.parametrize("model", [TransactionBatchCreateRequest, TransactionItemInput])
def test_a_flood_of_unknown_keys_is_one_error(model: type[BaseModel]) -> None:
    # Reported one by one they cost about 1 KB each: a 4 MiB body used 400 MiB.
    with pytest.raises(ValidationError) as few:
        model.model_validate({f"k{i}": 0 for i in range(20)})
    with pytest.raises(ValidationError) as flood:
        model.model_validate({f"k{i}": 0 for i in range(51)})

    assert [e["type"] for e in few.value.errors()].count("extra_forbidden") == 20
    assert [(e["loc"], e["type"]) for e in flood.value.errors()] == [((), "value_error")]


@pytest.mark.parametrize(
    ("field", "value"), [("anomaly_category", "OUTLIER_IQR"), ("severity", "SEVERE")]
)
def test_flagged_anomaly_response_rejects_unknown_categories_and_severities(
    field: str, value: str
) -> None:
    with pytest.raises(ValidationError, match=field):
        FlaggedTransactionAnomalyResponse.model_validate(_flagged(uuid.uuid4(), **{field: value}))


def test_batch_summary_is_built_from_the_orm_row_without_internal_fields() -> None:
    batch = _batch(storage_key=f"{uuid.uuid4()}.batch.json")

    dumped = TransactionBatchEvaluationSummaryResponse.model_validate(batch).model_dump(mode="json")

    assert set(dumped) == set(COMPONENTS["TransactionBatchEvaluationSummaryResponse"]["properties"])
    assert "storage_key" not in dumped
    assert "anomalies" not in dumped
    assert dumped["id"] == str(batch.id)
    assert (dumped["batch_risk_score"], dumped["risk_tier"]) == (64.74, "ELEVATED")


def test_a_shared_sample_batch_has_a_null_owner() -> None:
    summary = TransactionBatchEvaluationSummaryResponse.model_validate(
        _batch(user_id=None, is_sample=True)
    )

    assert summary.user_id is None
    assert summary.is_sample is True


def test_a_queued_batch_has_no_completion_time() -> None:
    summary = TransactionBatchEvaluationSummaryResponse.model_validate(
        _batch(status="QUEUED", completed_at=None, anomaly_count=0)
    )

    assert (summary.status, summary.completed_at, summary.error_message) == ("QUEUED", None, None)


@pytest.mark.parametrize("batch_risk_score", [-0.01, 100.01])
def test_batch_summary_refuses_an_unclamped_risk_score(batch_risk_score: float) -> None:
    with pytest.raises(ValidationError, match="batch_risk_score"):
        TransactionBatchEvaluationSummaryResponse.model_validate(
            _batch(batch_risk_score=batch_risk_score)
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [("status", "PENDING"), ("evaluation_mode", "HYBRID"), ("risk_tier", "HIGH")],
)
def test_batch_summary_rejects_values_outside_the_enums(field: str, value: str) -> None:
    with pytest.raises(ValidationError, match=field):
        TransactionBatchEvaluationSummaryResponse.model_validate(_batch(**{field: value}))


def test_batch_evaluation_response_adds_the_flagged_anomalies_to_the_summary() -> None:
    batch = _batch()
    batch.anomalies = [_flagged(batch.id), _flagged(batch.id, transaction_id="TXN-006")]

    response = TransactionBatchEvaluationResponse.model_validate(batch)

    assert isinstance(response, TransactionBatchEvaluationSummaryResponse)
    assert [anomaly.transaction_id for anomaly in response.anomalies] == ["TXN-005", "TXN-006"]
    dumped = response.model_dump(mode="json")
    assert set(dumped) == set(COMPONENTS["TransactionBatchEvaluationResponse"]["properties"])
    assert set(dumped) - {"anomalies"} == set(
        TransactionBatchEvaluationSummaryResponse.model_fields
    )


def test_batch_list_response_holds_summaries_and_a_total() -> None:
    listing = TransactionBatchEvaluationListResponse(
        items=[
            TransactionBatchEvaluationSummaryResponse.model_validate(_batch()),
            TransactionBatchEvaluationSummaryResponse.model_validate(
                _batch(user_id=None, is_sample=True)
            ),
        ],
        total=2,
    )

    dumped = listing.model_dump(mode="json")

    assert dumped["total"] == 2
    assert [item["is_sample"] for item in dumped["items"]] == [False, True]
    assert all("anomalies" not in item for item in dumped["items"])


# --- Clamping helpers (FR-009, FR-010) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-25.0, 0.0),
        (-0.001, 0.0),
        (0.0, 0.0),
        (42.0, 42.0),
        (64.736, 64.74),
        (64.734, 64.73),
        (99.999, 100.0),
        (100.0, 100.0),
        (100.01, 100.0),
        (250.0, 100.0),
        (math.inf, 100.0),
        (-math.inf, 0.0),
        (87, 87.0),
    ],
)
def test_clamp_batch_risk_score_bounds_and_rounds_to_two_decimals(
    value: float, expected: float
) -> None:
    clamped = clamp_batch_risk_score(value)

    assert clamped == expected
    assert type(clamped) is float


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-3.0, 0.0),
        (-0.00001, 0.0),
        (0.0, 0.0),
        (0.5, 0.5),
        (0.85, 0.85),
        (0.123456, 0.1235),
        (0.99996, 1.0),
        (1.0, 1.0),
        (1.0001, 1.0),
        (95.0, 1.0),
        (math.inf, 1.0),
        (-math.inf, 0.0),
        (1, 1.0),
    ],
)
def test_clamp_confidence_score_bounds_and_rounds_to_four_decimals(
    value: float, expected: float
) -> None:
    clamped = clamp_confidence_score(value)

    assert clamped == expected
    assert type(clamped) is float


def test_clamped_scores_always_fit_the_public_response_bounds() -> None:
    for raw in (-1e9, -1.0, 0.0, 0.33333, 1.0, 55.555, 100.0, 1e9):
        TransactionBatchEvaluationSummaryResponse.model_validate(
            _batch(batch_risk_score=clamp_batch_risk_score(raw))
        )
        FlaggedTransactionAnomalyResponse.model_validate(
            _flagged(uuid.uuid4(), confidence_score=clamp_confidence_score(raw))
        )


def test_clamp_batch_risk_score_rejects_nan() -> None:
    # min(100.0, nan) is 100.0: without the guard a NaN score would read as maximum risk.
    with pytest.raises(ValueError, match=r"^batch_risk_score must not be NaN$"):
        clamp_batch_risk_score(math.nan)


def test_clamp_confidence_score_rejects_nan() -> None:
    with pytest.raises(ValueError, match=r"^confidence_score must not be NaN$"):
        clamp_confidence_score(math.nan)
