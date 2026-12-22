"""T002: `MaintenanceSweepResponse` mirrors `specs/openapi.yaml` (DB-free)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from app.schemas.maintenance import MaintenanceSweepResponse

SPEC_PATH = Path(__file__).resolve().parents[3] / "specs" / "openapi.yaml"
COMPONENT: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))["components"][
    "schemas"
]["MaintenanceSweepResponse"]
PROSE_KEYS = frozenset({"title", "description", "example", "examples"})
COUNTERS = (
    "recovered_audit_jobs",
    "recovered_batch_evaluations",
    "deleted_demo_users",
    "deleted_audit_jobs",
    "deleted_batch_evaluations",
    "deleted_refresh_tokens",
    "deleted_local_files",
)
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def _normalize(node: Any) -> Any:
    if isinstance(node, list):
        return [_normalize(item) for item in node]
    if not isinstance(node, dict):
        return node
    normalized = {
        key: _normalize(value)
        for key, value in node.items()
        if key not in PROSE_KEYS or key == "properties"
    }
    if "required" in normalized:
        normalized["required"] = sorted(normalized["required"])
    return normalized


def _counts(**overrides: object) -> dict[str, object]:
    return {**dict.fromkeys(COUNTERS, 0), "executed_at": NOW, **overrides}


def test_schema_matches_the_openapi_component() -> None:
    generated = MaintenanceSweepResponse.model_json_schema()

    assert _normalize(generated) == _normalize(COMPONENT)


def test_schema_forbids_extra_fields() -> None:
    assert MaintenanceSweepResponse.model_config.get("extra") == "forbid"
    with pytest.raises(ValidationError):
        MaintenanceSweepResponse.model_validate(_counts(deleted_webhook_logs=0))


@pytest.mark.parametrize("counter", COUNTERS)
def test_counters_must_not_be_negative(counter: str) -> None:
    with pytest.raises(ValidationError, match=counter):
        MaintenanceSweepResponse.model_validate(_counts(**{counter: -1}))


def test_response_serializes_counts_and_a_utc_timestamp() -> None:
    response = MaintenanceSweepResponse.model_validate(_counts(recovered_audit_jobs=2))

    assert response.model_dump(mode="json") == {
        "recovered_audit_jobs": 2,
        "recovered_batch_evaluations": 0,
        "deleted_demo_users": 0,
        "deleted_audit_jobs": 0,
        "deleted_batch_evaluations": 0,
        "deleted_refresh_tokens": 0,
        "deleted_local_files": 0,
        "executed_at": "2026-12-07T12:00:00Z",
    }
