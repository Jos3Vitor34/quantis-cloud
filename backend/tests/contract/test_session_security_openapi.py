"""Contract tests for feature 008 against the canonical `specs/openapi.yaml`.

The feature 008 contract copy must be byte-identical to the canonical spec, which now holds 21
operations and 20 error codes. The generated `/openapi.json` must match it as a whole: exactly
the canonical operations, each structurally equal to the spec (operationId, tags, security,
request body, parameters, response codes, content and headers), exactly the canonical component
schemas (plus the app's named `ErrorCode` enum) and the same security schemes. Feature 008's own
operations, `POST /api/v1/auth/logout-all` and `POST /api/v1/auth/change-password`, are also
checked live.

Structural constraints must match exactly; prose, `servers`, the top-level `tags` list and
`info.contact` are not compared (see test_audits_openapi.py).
"""

import asyncio
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services import auth_service
from tests.contract.openapi_helpers import (
    FEATURE_008_ERROR_CODES,
    FEATURE_008_OPERATIONS,
    FEATURE_008_SCHEMAS,
    error_code_enum,
    generated_spec,
    normalize_schema,
    operations,
)
from tests.utils import build_app

SPECS_DIR = Path(__file__).resolve().parents[3] / "specs"
CANONICAL = SPECS_DIR / "openapi.yaml"
CONTRACT_COPY = (
    SPECS_DIR / "008-session-security-and-password-management" / "contracts" / "openapi.yaml"
)
SPEC: dict[str, Any] = yaml.safe_load(CANONICAL.read_text(encoding="utf-8"))
SPEC_OPERATIONS = sorted(operations(SPEC))

LOGOUT_ALL_PATH = "/api/v1/auth/logout-all"
CHANGE_PASSWORD_PATH = "/api/v1/auth/change-password"
CREDENTIALS = {"email": "analyst@quantis.io", "password": "StrongAuditPass2026!"}
CHANGE = {
    "current_password": CREDENTIALS["password"],
    "new_password": "RotatedAuditPass2026!",
}


def assert_conforms(response: httpx.Response, path: str) -> None:
    """The status code, documented headers and JSON body must all match the canonical spec."""
    documented = SPEC["paths"][path]["post"]["responses"]
    assert str(response.status_code) in documented, (
        f"POST {path} returned undocumented status {response.status_code}"
    )
    operation_response = documented[str(response.status_code)]
    for header in operation_response.get("headers", {}):
        assert header in response.headers, f"documented header {header} is missing"
    schema = operation_response["content"]["application/json"]["schema"]
    Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


def spec_accepts(body: dict[str, Any]) -> bool:
    schema = SPEC["components"]["schemas"]["ChangePasswordRequest"]
    return Draft202012Validator(schema).is_valid(body)


# --- The canonical spec and the feature 008 copy -------------------------------------------------


def test_the_feature_008_contract_copy_is_byte_identical_to_the_canonical_spec() -> None:
    assert CONTRACT_COPY.read_bytes() == CANONICAL.read_bytes()


def test_the_canonical_spec_declares_21_operations_and_20_error_codes() -> None:
    codes = error_code_enum(SPEC)

    assert len(SPEC_OPERATIONS) == 21
    assert len(codes) == len(set(codes)) == 20


def test_only_the_operations_that_need_the_storage_document_its_503() -> None:
    unavailable = {
        operation["operationId"]: operation["responses"]["503"]
        for operation in operations(SPEC).values()
        if "503" in operation["responses"]
    }

    assert set(unavailable) == {
        "createAuditJob",
        "createTransactionBatchEvaluation",
        "exportAuditWorkbook",
    }
    for response in unavailable.values():
        assert "`STORAGE_UNAVAILABLE`" in response["description"]
        assert "headers" not in response  # nobody knows when it will be back


def test_backend_error_codes_are_the_canonical_ones_in_order() -> None:
    from app.core.exceptions import ErrorCode

    assert [code.value for code in ErrorCode] == error_code_enum(SPEC)


def test_the_spec_declares_what_feature_008_added() -> None:
    assert set(SPEC_OPERATIONS) >= FEATURE_008_OPERATIONS
    assert set(SPEC["components"]["schemas"]) >= FEATURE_008_SCHEMAS
    assert set(error_code_enum(SPEC)) >= FEATURE_008_ERROR_CODES
    for path, operation_id, statuses in (
        (LOGOUT_ALL_PATH, "logoutAllSessions", {"200", "401", "413"}),
        (CHANGE_PASSWORD_PATH, "changePassword", {"200", "401", "403", "413", "422", "429"}),
    ):
        operation = SPEC["paths"][path]["post"]
        assert operation["operationId"] == operation_id
        assert operation["tags"] == ["auth"]
        assert operation["security"] == [{"BearerAuth": []}]
        assert set(operation["responses"]) == statuses


# --- Whole-API parity of the generated /openapi.json ---------------------------------------------


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    return generated_spec()


def test_generated_openapi_declares_exactly_the_canonical_operations(
    generated: dict[str, Any],
) -> None:
    assert generated["openapi"] == SPEC["openapi"]
    assert (generated["info"]["title"], generated["info"]["version"]) == (
        SPEC["info"]["title"],
        SPEC["info"]["version"],
    )
    assert sorted(operations(generated)) == SPEC_OPERATIONS


@pytest.mark.parametrize(("path", "method"), SPEC_OPERATIONS)
def test_every_generated_operation_matches_the_canonical_spec(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    assert (path, method) in operations(generated), f"{method.upper()} {path} is not served"
    actual = operations(generated)[(path, method)]
    documented = SPEC["paths"][path][method]
    actual_schemas = generated["components"]["schemas"]
    spec_schemas = SPEC["components"]["schemas"]

    for key in ("operationId", "tags", "security"):
        assert actual.get(key) == documented.get(key), key
    assert normalize_schema(actual.get("requestBody"), actual_schemas) == normalize_schema(
        documented.get("requestBody"), spec_schemas
    )
    assert normalize_schema(actual.get("parameters", []), actual_schemas) == normalize_schema(
        documented.get("parameters", []), spec_schemas
    )
    assert set(actual["responses"]) == set(documented["responses"])
    for status_code, response in documented["responses"].items():
        produced = actual["responses"][status_code]
        assert normalize_schema(produced.get("content"), actual_schemas) == normalize_schema(
            response.get("content"), spec_schemas
        ), status_code
        assert normalize_schema(produced.get("headers"), actual_schemas) == normalize_schema(
            response.get("headers"), spec_schemas
        ), status_code


def test_generated_component_schemas_are_exactly_the_canonical_ones(
    generated: dict[str, Any],
) -> None:
    # ErrorCode is the app's named enum, which the spec inlines in ErrorResponse.
    actual = generated["components"]["schemas"]
    canonical = SPEC["components"]["schemas"]

    assert set(actual) - {"ErrorCode"} == set(canonical)
    for name in canonical:
        assert normalize_schema(actual[name], actual) == normalize_schema(
            canonical[name], canonical
        ), name


def test_generated_security_schemes_match_the_canonical_spec(generated: dict[str, Any]) -> None:
    assert normalize_schema(generated["components"]["securitySchemes"], {}) == normalize_schema(
        SPEC["components"]["securitySchemes"], {}
    )


# --- Live: POST /api/v1/auth/logout-all and POST /api/v1/auth/change-password -------------------


async def sign_in(client: httpx.AsyncClient) -> dict[str, str]:
    """The bearer header of a registered user."""
    await client.post("/api/v1/auth/register", json=CREDENTIALS)
    session = (await client.post("/api/v1/auth/login", json=CREDENTIALS)).json()
    return {"Authorization": f"Bearer {session['access_token']}"}


@pytest.fixture
async def configured_client(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    """One password change an hour, and no patience for a password slot."""
    monkeypatch.setenv("PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR", "1")
    monkeypatch.setenv("PASSWORD_OP_TIMEOUT_SECONDS", "0.1")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_logout_all_conforms_to_message_response(client: httpx.AsyncClient) -> None:
    response = await client.post(LOGOUT_ALL_PATH, headers=await sign_in(client))

    assert response.status_code == 200
    assert_conforms(response, LOGOUT_ALL_PATH)


async def test_a_password_change_conforms_to_token_response(client: httpx.AsyncClient) -> None:
    assert spec_accepts(CHANGE)

    response = await client.post(CHANGE_PASSWORD_PATH, json=CHANGE, headers=await sign_in(client))

    assert response.status_code == 200
    assert_conforms(response, CHANGE_PASSWORD_PATH)


@pytest.mark.parametrize("path", [LOGOUT_ALL_PATH, CHANGE_PASSWORD_PATH])
async def test_missing_and_revoked_tokens_conform_to_error_response(
    path: str, client: httpx.AsyncClient
) -> None:
    headers = await sign_in(client)
    await client.post(LOGOUT_ALL_PATH, headers=headers)

    missing = await client.post(path, json=CHANGE)
    revoked = await client.post(path, json=CHANGE, headers=headers)

    for response, code in ((missing, "AUTH_TOKEN_INVALID"), (revoked, "AUTH_TOKEN_REVOKED")):
        assert response.status_code == 401
        assert_conforms(response, path)
        assert response.json()["error_code"] == code


@pytest.mark.parametrize("path", [LOGOUT_ALL_PATH, CHANGE_PASSWORD_PATH])
async def test_an_oversized_body_conforms_to_error_response(
    path: str, client: httpx.AsyncClient
) -> None:
    response = await client.post(path, content=b" " * (16 * 1024 + 1))

    assert response.status_code == 413
    assert_conforms(response, path)
    assert response.json()["error_code"] == "VALIDATION_ERROR"


async def test_a_wrong_current_password_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    body = {**CHANGE, "current_password": "not-the-password"}

    response = await client.post(CHANGE_PASSWORD_PATH, json=body, headers=await sign_in(client))

    assert response.status_code == 403
    assert_conforms(response, CHANGE_PASSWORD_PATH)
    assert response.json()["error_code"] == "AUTH_INVALID_CREDENTIALS"


async def test_a_demo_password_change_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    demo = (await client.post("/api/v1/auth/demo")).json()

    response = await client.post(
        CHANGE_PASSWORD_PATH,
        json=CHANGE,
        headers={"Authorization": f"Bearer {demo['access_token']}"},
    )

    assert response.status_code == 403
    assert_conforms(response, CHANGE_PASSWORD_PATH)
    assert response.json()["error_code"] == "AUTH_DEMO_FORBIDDEN"


# The API must accept exactly the bodies the spec accepts.
@pytest.mark.parametrize(
    "body",
    [
        pytest.param({**CHANGE, "new_password": "Passw0rd"}, id="8-chars-letter-and-digit"),
        pytest.param({**CHANGE, "new_password": "Passw0r"}, id="7-chars-too-short"),
        pytest.param({**CHANGE, "new_password": "a" * 127 + "1"}, id="128-chars"),
        pytest.param({**CHANGE, "new_password": "a" * 128 + "1"}, id="129-chars-too-long"),
        pytest.param({**CHANGE, "new_password": "12345678"}, id="digits-only"),
        pytest.param({**CHANGE, "new_password": "abcdefgh"}, id="letters-only"),
        pytest.param({**CHANGE, "current_password": ""}, id="empty-current"),
        pytest.param({**CHANGE, "current_password": "a" * 129}, id="long-current"),
        pytest.param({**CHANGE, "extra": 1}, id="unknown-field"),
        pytest.param({"new_password": CHANGE["new_password"]}, id="missing-current"),
        pytest.param({"current_password": CHANGE["current_password"]}, id="missing-new"),
    ],
)
async def test_password_change_bodies_are_accepted_as_the_spec_says(
    body: dict[str, Any], client: httpx.AsyncClient
) -> None:
    response = await client.post(CHANGE_PASSWORD_PATH, json=body, headers=await sign_in(client))

    assert response.status_code == (200 if spec_accepts(body) else 422)
    assert_conforms(response, CHANGE_PASSWORD_PATH)


async def test_an_unchanged_password_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    body = {**CHANGE, "new_password": CHANGE["current_password"]}

    response = await client.post(CHANGE_PASSWORD_PATH, json=body, headers=await sign_in(client))

    assert response.status_code == 422
    assert_conforms(response, CHANGE_PASSWORD_PATH)


async def test_a_spent_password_budget_conforms_to_error_response(
    configured_client: httpx.AsyncClient,
) -> None:
    headers = await sign_in(configured_client)
    wrong = {**CHANGE, "current_password": "not-the-password"}
    await configured_client.post(CHANGE_PASSWORD_PATH, json=wrong, headers=headers)

    response = await configured_client.post(CHANGE_PASSWORD_PATH, json=CHANGE, headers=headers)

    assert response.status_code == 429
    assert_conforms(response, CHANGE_PASSWORD_PATH)
    assert response.json()["error_code"] == "AUTH_RATE_LIMITED"


async def test_a_saturated_password_pool_conforms_to_error_response(
    configured_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = await sign_in(configured_client)
    release = threading.Event()

    def blocked_verify(password: str, hashed_password: str) -> bool:
        release.wait(timeout=10)
        return False

    monkeypatch.setattr(auth_service, "verify_password", blocked_verify)
    holders = [asyncio.create_task(auth_service.verify_credentials(None, "x")) for _ in range(2)]
    await asyncio.sleep(0.05)  # both Argon2id slots are now taken
    try:
        response = await configured_client.post(CHANGE_PASSWORD_PATH, json=CHANGE, headers=headers)
    finally:
        release.set()
        await asyncio.gather(*holders, return_exceptions=True)

    assert response.status_code == 429
    assert_conforms(response, CHANGE_PASSWORD_PATH)
    assert response.headers["Retry-After"] == "5"
