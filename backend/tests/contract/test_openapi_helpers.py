"""The structural comparison's own rules (DB-free)."""

from tests.contract.openapi_helpers import normalize_schema


def test_format_binary_beside_content_media_type_is_the_same_upload_schema() -> None:
    # OpenAPI 3.1 writes a file as `contentMediaType`; FastAPI >= 0.165 also keeps 3.0's
    # `format: binary`. Both describe the same bytes.
    generated = {
        "type": "string",
        "format": "binary",
        "contentMediaType": "application/octet-stream",
    }
    canonical = {"type": "string", "contentMediaType": "application/octet-stream"}

    assert normalize_schema(generated, {}) == normalize_schema(canonical, {})


def test_format_binary_alone_is_kept() -> None:
    # The export response declares `format: binary` without a media type; it stays compared.
    assert normalize_schema({"type": "string", "format": "binary"}, {}) == {
        "type": "string",
        "format": "binary",
    }


def test_other_formats_beside_content_media_type_are_kept() -> None:
    schema = {"type": "string", "format": "byte", "contentMediaType": "image/png"}

    assert normalize_schema(schema, {}) == schema
