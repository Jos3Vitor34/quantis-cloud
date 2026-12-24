"""Feature 004 schemas: the health probe and transaction batch anomaly evaluation.

Each model mirrors the component of the same name in `specs/openapi.yaml`.
"""

import math
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.anomaly import AnomalySeverity
from app.models.base import ProseLanguage
from app.models.transaction_batch import (
    BatchEvaluationMode,
    BatchEvaluationStatus,
    BatchRiskTier,
    TransactionAnomalyCategory,
)
from app.schemas.text import STORABLE

MAX_BATCH_TRANSACTIONS = 1000
# Keys one request object may have; the largest one defines six.
MAX_REQUEST_OBJECT_KEYS = 50
BATCH_RISK_SCORE_MAX = 100.0
CONFIDENCE_SCORE_MAX = 1.0


def clamp_batch_risk_score(v: float) -> float:
    """A batch risk score forced into `[0.0, 100.0]`, to 2 decimal places (FR-010)."""
    value = float(v)
    # min(100.0, nan) is 100.0, so NaN would otherwise read as the maximum risk.
    if math.isnan(value):
        raise ValueError("batch_risk_score must not be NaN")
    return round(max(0.0, min(BATCH_RISK_SCORE_MAX, value)), 2)


def clamp_confidence_score(v: float) -> float:
    """An entry confidence score forced into `[0.0, 1.0]`, to 4 decimal places (FR-010)."""
    value = float(v)
    if math.isnan(value):
        raise ValueError("confidence_score must not be NaN")
    return round(max(0.0, min(CONFIDENCE_SCORE_MAX, value)), 4)


def _without_null_default(schema: dict[str, Any]) -> None:
    # openapi.yaml documents the optional strings without `default: null`.
    schema.pop("default", None)


def _trimmed(min_length: int, max_length: int) -> StringConstraints:
    # Whitespace is stripped first, so the length limits apply to the trimmed text.
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


class _StrictModel(BaseModel):
    # openapi.yaml marks every schema here `additionalProperties: false`.
    model_config = ConfigDict(extra="forbid")


class _ResponseModel(BaseModel):
    # ORM rows (TransactionBatchEvaluation, FlaggedTransactionAnomaly) are read directly.
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class HealthResponse(_StrictModel):
    # openapi.yaml lists every field as required in the response, defaults included.
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)

    status: Literal["ok"] = "ok"
    service: str = "quantis-api"
    environment: Literal["local", "staging", "production"]
    version: str = "0.1.0"


class _RequestModel(_StrictModel):
    @model_validator(mode="before")
    @classmethod
    def refuse_a_flood_of_keys(cls, data: Any) -> Any:
        # Pydantic reports every unknown key, at about 1 KB each.
        if isinstance(data, dict) and len(data) > MAX_REQUEST_OBJECT_KEYS:
            raise ValueError("too many keys")
        return data


class TransactionItemInput(_RequestModel):
    transaction_id: Annotated[str, _trimmed(1, 128), STORABLE]
    timestamp: Annotated[str, _trimmed(4, 64), STORABLE]
    # Finite: NaN and the infinities would poison every batch total.
    amount: float = Field(allow_inf_nan=False)
    counterparty: Annotated[str, _trimmed(1, 255), STORABLE]
    category: Annotated[
        str | None, Field(max_length=128, json_schema_extra=_without_null_default), STORABLE
    ] = None
    description: Annotated[
        str | None, Field(max_length=500, json_schema_extra=_without_null_default), STORABLE
    ] = None


class TransactionBatchCreateRequest(_RequestModel):
    batch_name: Annotated[str, _trimmed(1, 255), STORABLE]
    currency: str = Field(default="USD", min_length=3, max_length=8, pattern=r"^[A-Z]{3,8}$")
    language: ProseLanguage = "en"
    sync: bool = True
    transactions: list[TransactionItemInput] = Field(
        min_length=1, max_length=MAX_BATCH_TRANSACTIONS
    )


class FlaggedTransactionAnomalyResponse(_ResponseModel):
    id: uuid.UUID
    batch_evaluation_id: uuid.UUID
    transaction_id: str
    row_index: int
    anomaly_category: TransactionAnomalyCategory
    severity: AnomalySeverity
    confidence_score: float = Field(ge=0.0, le=CONFIDENCE_SCORE_MAX)
    amount: float
    counterparty: str
    transaction_timestamp: str
    audit_flags: list[str]
    explanation: str
    created_at: datetime


class TransactionBatchEvaluationSummaryResponse(_ResponseModel):
    # storage_key is internal (the queued payload's object key) and deliberately absent.
    id: uuid.UUID
    user_id: uuid.UUID | None
    is_sample: bool
    batch_name: str
    status: BatchEvaluationStatus
    evaluation_mode: BatchEvaluationMode
    is_fallback: bool
    model_name: str
    currency: str
    language: ProseLanguage
    total_transactions: int
    total_monetary_volume: float
    total_anomalous_exposure: float
    batch_risk_score: float = Field(ge=0.0, le=BATCH_RISK_SCORE_MAX)
    risk_tier: BatchRiskTier
    anomaly_count: int
    summary_narrative: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class TransactionBatchEvaluationResponse(TransactionBatchEvaluationSummaryResponse):
    anomalies: list[FlaggedTransactionAnomalyResponse]


class TransactionBatchEvaluationListResponse(_ResponseModel):
    items: list[TransactionBatchEvaluationSummaryResponse]
    total: int
