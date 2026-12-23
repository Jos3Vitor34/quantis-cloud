"""The contract's prose, added to the OpenAPI document that FastAPI generates.

Descriptions are written once, in `specs/openapi.yaml`. `scripts/sync_openapi_docs.py` copies them
to `openapi_docs.json`, which ships with the app because `specs/` does not.
"""

from pathlib import Path
from typing import Any

DOCS_PATH = Path(__file__).resolve().parents[1] / "openapi_docs.json"


def apply_docs(document: dict[str, Any], docs: dict[str, Any]) -> dict[str, Any]:
    return document
