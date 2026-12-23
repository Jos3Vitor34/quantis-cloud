"""The prose of `specs/openapi.yaml` must be complete, and it must reach `/openapi.json`.

The contract is the only place where descriptions are written. `scripts/sync_openapi_docs.py`
copies them to `app/openapi_docs.json`, because the production image does not hold `specs/`, and
the app adds them to the document FastAPI generates. The structure is compared elsewhere
(test_operational_hardening_openapi.py).
"""

from pathlib import Path
from typing import Any

import yaml
from scripts.sync_openapi_docs import collect_docs, render_docs

from app.core.openapi_docs import DOCS_PATH
from tests.contract.openapi_helpers import generated_spec, operations

CONTRACT = Path(__file__).resolve().parents[3] / "specs" / "openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))


def test_every_operation_of_the_contract_is_described() -> None:
    assert [
        operation["operationId"]
        for operation in operations(SPEC).values()
        if not operation.get("description")
    ] == []


def test_every_parameter_of_the_contract_is_described() -> None:
    assert [
        f"{operation['operationId']}.{parameter['name']}"
        for operation in operations(SPEC).values()
        for parameter in operation.get("parameters", [])
        if not parameter.get("description")
    ] == []


def test_every_field_of_the_contract_is_described() -> None:
    assert [
        f"{name}.{field}"
        for name, schema in SPEC["components"]["schemas"].items()
        for field, definition in schema.get("properties", {}).items()
        if not definition.get("description")
    ] == []


def test_the_generated_document_carries_the_prose_of_the_contract() -> None:
    assert collect_docs(generated_spec()) == collect_docs(SPEC)


def test_the_stored_prose_is_the_contracts() -> None:
    assert DOCS_PATH.read_text(encoding="utf-8") == render_docs(SPEC), (
        "Run `python -m scripts.sync_openapi_docs` from backend/ after editing specs/openapi.yaml."
    )
