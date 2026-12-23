"""Spec-agnostic helpers shared by the OpenAPI contract test modules."""

from typing import Any

HTTP_METHODS = ("get", "post", "put", "patch", "delete")
# Documentation-only keys: FastAPI/Pydantic and the hand-written spec word these differently.
PROSE_KEYS = frozenset({"title", "description", "example", "examples"})
# What feature 008 added to the canonical spec. The copies of earlier features do not have it.
FEATURE_008_OPERATIONS = frozenset(
    {("/api/v1/auth/logout-all", "post"), ("/api/v1/auth/change-password", "post")}
)
FEATURE_008_SCHEMAS = frozenset({"ChangePasswordRequest"})
FEATURE_008_ERROR_CODES = frozenset({"AUTH_DEMO_FORBIDDEN"})


def generated_spec() -> dict[str, Any]:
    from app.main import create_app

    return create_app().openapi()


def operations(spec: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (path, method): operation
        for path, item in spec["paths"].items()
        for method, operation in item.items()
        if method in HTTP_METHODS
    }


def referenced_schemas(node: Any, components: dict[str, Any], found: set[str]) -> set[str]:
    """Names of every component schema reachable from `node` through `$ref`s."""
    if isinstance(node, list):
        for item in node:
            referenced_schemas(item, components, found)
    elif isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            name = ref.rsplit("/", 1)[-1]
            if name not in found:
                found.add(name)
                referenced_schemas(components[name], components, found)
        for value in node.values():
            referenced_schemas(value, components, found)
    return found


def error_code_enum(spec: dict[str, Any]) -> list[str]:
    error_code = spec["components"]["schemas"]["ErrorResponse"]["properties"]["error_code"]
    return list(error_code["enum"])


def without_error_code_enum(error_response: dict[str, Any]) -> dict[str, Any]:
    """`ErrorResponse` with every rule but the list of codes, which grows with each feature."""
    properties = dict(error_response["properties"])
    properties["error_code"] = {
        key: value for key, value in properties["error_code"].items() if key != "enum"
    }
    return {**error_response, "properties": properties}


def normalize_schema(node: Any, components: dict[str, Any]) -> Any:
    """Inline `$ref`s and drop prose so only structural constraints are compared."""
    if isinstance(node, list):
        return [normalize_schema(item, components) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        return (
            {"$ref": name}
            if name != "ErrorCode"
            else normalize_schema(components[name], components)
        )
    normalized = {
        key: normalize_schema(value, components)
        for key, value in node.items()
        if key not in PROSE_KEYS and key != "properties"
    }
    if "properties" in node:
        # Property names are data, not prose: keep a field called `description` or `title`.
        normalized["properties"] = {
            name: normalize_schema(schema, components)
            for name, schema in node["properties"].items()
        }
    if "const" in normalized:  # Pydantic's spelling of a one-value enum
        normalized["enum"] = [normalized.pop("const")]
    # OpenAPI 3.1 writes a file as `contentMediaType`; FastAPI >= 0.165 also keeps 3.0's
    # `format: binary` beside it. Alone, `format: binary` is still compared.
    if "contentMediaType" in normalized and normalized.get("format") == "binary":
        del normalized["format"]
    # A schema's `required` is a list of names; a parameter's or request body's is a boolean.
    if isinstance(normalized.get("required"), list):
        normalized["required"] = sorted(normalized["required"])
    return normalized
