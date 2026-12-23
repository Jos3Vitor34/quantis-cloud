"""The contract's prose, added to the OpenAPI document that FastAPI generates.

Descriptions are written once, in `specs/openapi.yaml`. `scripts/sync_openapi_docs.py` copies them
to `openapi_docs.json`, which ships with the app because `specs/` does not.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI

DOCS_PATH = Path(__file__).resolve().parents[1] / "openapi_docs.json"
# A path item may also hold keys that are not operations, such as `parameters`.
HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete"})


def apply_docs(document: dict[str, Any], docs: dict[str, Any]) -> None:
    """Describe what the contract names. `ErrorCode`, for one, exists only in the app."""
    document["info"].update(docs["info"])
    document["tags"] = docs["tags"]
    for path_item in document["paths"].values():
        for method, operation in path_item.items():
            if method not in HTTP_METHODS:
                continue
            described = docs["operations"].get(operation["operationId"])
            if described is None:
                continue
            operation.update(described["prose"])
            for parameter in operation.get("parameters", []):
                parameter.update(described["parameters"].get(parameter["name"], {}))
    for name, schema in document["components"]["schemas"].items():
        fields = docs["schemas"].get(name, {})
        for field, definition in schema.get("properties", {}).items():
            definition.update(fields.get(field, {}))


def describe_api(app: FastAPI) -> None:
    """Make `app.openapi()`, and so `/openapi.json` and `/docs`, carry the contract's prose."""
    generate: Callable[[], dict[str, Any]] = app.openapi
    described: dict[str, Any] | None = None

    def openapi() -> dict[str, Any]:
        nonlocal described
        document = generate()
        # FastAPI caches the document, and builds a new one when the routes change.
        if document is not described:
            apply_docs(document, json.loads(DOCS_PATH.read_text(encoding="utf-8")))
            described = document
        return document

    app.openapi = openapi  # type: ignore[method-assign]
