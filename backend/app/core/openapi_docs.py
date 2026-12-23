"""The contract's prose, added to the OpenAPI document that FastAPI generates.

Descriptions are written once, in `specs/openapi.yaml`. `scripts/sync_openapi_docs.py` copies them
to `openapi_docs.json`, which ships with the app because `specs/` does not.
"""

import json
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI

DOCS_PATH = Path(__file__).resolve().parents[1] / "openapi_docs.json"


@lru_cache
def _load_docs() -> dict[str, Any]:
    docs: dict[str, Any] = json.loads(DOCS_PATH.read_text(encoding="utf-8"))
    return docs


def apply_docs(document: dict[str, Any], docs: dict[str, Any]) -> dict[str, Any]:
    """Only what the contract names is described: `ErrorCode`, for one, exists only in the app."""
    document["info"]["description"] = docs["description"]
    document["tags"] = docs["tags"]
    for path_item in document["paths"].values():
        for operation in path_item.values():
            prose = docs["operations"].get(operation["operationId"])
            if prose is None:
                continue
            operation["description"] = prose["description"]
            for parameter in operation.get("parameters", []):
                if parameter["name"] in prose["parameters"]:
                    parameter["description"] = prose["parameters"][parameter["name"]]
    for name, schema in document["components"]["schemas"].items():
        described = docs["schemas"].get(name, {})
        for field, definition in schema.get("properties", {}).items():
            definition.update(described.get(field, {}))
    return document


def describe_api(app: FastAPI) -> None:
    """Make `app.openapi()`, and so `/openapi.json` and `/docs`, carry the contract's prose."""
    generate: Callable[[], dict[str, Any]] = app.openapi

    def openapi() -> dict[str, Any]:
        # FastAPI caches the document and rebuilds it if the routes change; applying the same
        # prose again changes nothing.
        return apply_docs(generate(), _load_docs())

    app.openapi = openapi  # type: ignore[method-assign]
