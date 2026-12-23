"""Copy the prose of `specs/openapi.yaml` to `app/openapi_docs.json`.

Run it from `backend/` after editing a description in the contract:

    python -m scripts.sync_openapi_docs
"""

import json
from pathlib import Path
from typing import Any

import yaml

from app.core.openapi_docs import DOCS_PATH, HTTP_METHODS

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "specs" / "openapi.yaml"
PROSE_KEYS = ("description", "example")


def _prose(node: dict[str, Any]) -> dict[str, Any]:
    return {key: node[key] for key in PROSE_KEYS if key in node}


def collect_docs(spec: dict[str, Any]) -> dict[str, Any]:
    """Every description and example of an OpenAPI document, by operation and schema."""
    return {
        "info": _prose(spec["info"]),
        "tags": spec.get("tags", []),
        "operations": {
            operation["operationId"]: {
                "prose": _prose(operation),
                "parameters": {
                    parameter["name"]: _prose(parameter)
                    for parameter in operation.get("parameters", [])
                },
            }
            for item in spec["paths"].values()
            for method, operation in item.items()
            if method in HTTP_METHODS
        },
        "schemas": {
            name: {field: _prose(node) for field, node in schema["properties"].items()}
            for name, schema in spec["components"]["schemas"].items()
            if "properties" in schema
        },
    }


def render_docs(spec: dict[str, Any]) -> str:
    return json.dumps(collect_docs(spec), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    spec = yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))
    DOCS_PATH.write_text(render_docs(spec), encoding="utf-8", newline="\n")
    print(f"Wrote {DOCS_PATH}")


if __name__ == "__main__":
    main()
