"""The prose of `specs/openapi.yaml` must be complete, and it must reach `/openapi.json`.

The contract is the only place where descriptions are written. `scripts/sync_openapi_docs.py`
copies them to `app/openapi_docs.json`, because the production image does not hold `specs/`, and
the app adds them to the document FastAPI generates. The structure is compared elsewhere
(test_operational_hardening_openapi.py).
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts.sync_openapi_docs import collect_docs, render_docs

from app.core import openapi_docs
from app.core.openapi_docs import DOCS_PATH, apply_docs
from app.main import create_app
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


def test_the_prose_is_applied_once_to_each_document_fastapi_builds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FastAPI caches the document and builds a new one when the routes change."""
    described: list[int] = []

    def recording(document: dict[str, Any], docs: dict[str, Any]) -> None:
        described.append(id(document))
        apply_docs(document, docs)

    monkeypatch.setattr(openapi_docs, "apply_docs", recording)
    app = create_app()

    first = app.openapi()
    assert app.openapi() is first
    assert len(described) == 1

    app.add_api_route("/not-in-the-contract", lambda: None, methods=["GET"])
    rebuilt = app.openapi()

    assert "/not-in-the-contract" in rebuilt["paths"]
    assert rebuilt["info"]["description"] == SPEC["info"]["description"]
    assert len(described) == 2


def test_what_the_contract_does_not_name_is_left_alone() -> None:
    """A path item may also hold keys that are not operations, such as `parameters`."""
    document: dict[str, Any] = {
        "info": {"title": "t"},
        "paths": {
            "/x": {
                "summary": "s",
                "parameters": [{"name": "id"}],
                "get": {"operationId": "known", "parameters": [{"name": "id"}, {"name": "new"}]},
                "post": {"operationId": "unknown"},
            }
        },
        "components": {"schemas": {"Known": {"properties": {"a": {}, "b": {}}}, "Enum": {}}},
    }
    docs = {
        "info": {},
        "tags": [],
        "operations": {
            "known": {"prose": {"description": "d"}, "parameters": {"id": {"description": "p"}}}
        },
        "schemas": {"Known": {"a": {"description": "f"}}},
    }

    apply_docs(document, docs)

    assert document["info"] == {"title": "t"}
    assert document["paths"]["/x"] == {
        "summary": "s",
        "parameters": [{"name": "id"}],
        "get": {
            "operationId": "known",
            "description": "d",
            "parameters": [{"name": "id", "description": "p"}, {"name": "new"}],
        },
        "post": {"operationId": "unknown"},
    }
    assert document["components"]["schemas"] == {
        "Known": {"properties": {"a": {"description": "f"}, "b": {}}},
        "Enum": {},
    }


def test_a_missing_description_is_left_out_of_the_stored_prose() -> None:
    """Not stored as null, which would make the published document invalid."""
    spec = {
        "info": {},
        "paths": {"/x": {"get": {"operationId": "x", "parameters": [{"name": "id"}]}}},
        "components": {"schemas": {}},
    }

    assert collect_docs(spec)["operations"] == {"x": {"prose": {}, "parameters": {"id": {}}}}
