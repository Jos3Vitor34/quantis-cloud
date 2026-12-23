"""Copy the prose of `specs/openapi.yaml` to `app/openapi_docs.json`.

Run it from `backend/` after editing a description in the contract:

    python -m scripts.sync_openapi_docs
"""

import json
from pathlib import Path
from typing import Any

import yaml

from app.core.openapi_docs import DOCS_PATH

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "specs" / "openapi.yaml"
METHODS = ("get", "post", "put", "patch", "delete")
FIELD_KEYS = ("description", "example")


def collect_docs(spec: dict[str, Any]) -> dict[str, Any]:
    """Every description (and field example) of an OpenAPI document, by operation and schema."""
    return {
        "description": spec["info"].get("description"),
        "tags": spec.get("tags"),
        "operations": {
            operation["operationId"]: {
                "description": operation.get("description"),
                "parameters": {
                    parameter["name"]: parameter.get("description")
                    for parameter in operation.get("parameters", [])
                },
            }
            for item in spec["paths"].values()
            for method, operation in item.items()
            if method in METHODS
        },
        "schemas": {
            name: {
                field: {key: definition[key] for key in FIELD_KEYS if key in definition}
                for field, definition in schema["properties"].items()
            }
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
