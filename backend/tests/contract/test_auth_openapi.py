"""Contract tests: live responses must conform to `specs/openapi.yaml` (the canonical spec)."""

import asyncio
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services import auth_service
from tests.utils import build_app

SPEC_PATH = Path(__file__).resolve().parents[3] / "specs" / "openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))

DEMO_PATH = "/api/v1/auth/demo"
ME_PATH = "/api/v1/auth/me"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
REFRESH_PATH = "/api/v1/auth/refresh"
LOGOUT_PATH = "/api/v1/auth/logout"

EXAMPLE_EMAIL = "analyst@quantis.io"
EXAMPLE_PASSWORD = "StrongAuditPass2026!"


def schema_validator(schema: dict[str, Any]) -> Draft202012Validator:
    # Resolve `#/components/...` refs against the spec by embedding it beside the schema.
    return Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    )


def request_validator(path: str, method: str) -> Draft202012Validator:
    body = SPEC["paths"][path][method]["requestBody"]["content"]["application/json"]
    return schema_validator(body["schema"])


def assert_conforms(response: httpx.Response, path: str, method: str) -> None:
    """The status code, documented headers and JSON body must all match the spec."""
    documented = SPEC["paths"][path][method]["responses"]
    assert str(response.status_code) in documented, (
        f"{method.upper()} {path} returned undocumented status {response.status_code}"
    )
    operation_response = documented[str(response.status_code)]

    for header in operation_response.get("headers", {}):
        assert header in response.headers, f"documented header {header} is missing"

    schema = operation_response["content"]["application/json"]["schema"]
    schema_validator(schema).validate(response.json())


async def test_demo_session_conforms_to_token_response(client: httpx.AsyncClient) -> None:
    response = await client.post(DEMO_PATH)

    assert response.status_code == 200
    assert_conforms(response, DEMO_PATH, "post")


async def test_me_conforms_to_user_response(client: httpx.AsyncClient) -> None:
    session = (await client.post(DEMO_PATH)).json()

    response = await client.get(
        ME_PATH, headers={"Authorization": f"Bearer {session['access_token']}"}
    )

    assert response.status_code == 200
    assert_conforms(response, ME_PATH, "get")


async def test_me_without_a_token_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    response = await client.get(ME_PATH)

    assert response.status_code == 401
    assert_conforms(response, ME_PATH, "get")


async def test_demo_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app: FastAPI = build_app(db_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.post(DEMO_PATH)).status_code == 200
        response = await client.post(DEMO_PATH)

    assert response.status_code == 429
    assert_conforms(response, DEMO_PATH, "post")
    assert response.json()["error_code"] == "AUTH_DEMO_RATE_LIMITED"


# --- POST /api/v1/auth/register ---------------------------------------------------------------


async def test_register_conforms_to_user_response(client: httpx.AsyncClient) -> None:
    payload = {"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}
    request_validator(REGISTER_PATH, "post").validate(payload)

    response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == 201
    assert_conforms(response, REGISTER_PATH, "post")


async def test_register_conflict_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    payload = {"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}
    await client.post(REGISTER_PATH, json=payload)

    response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == 409
    assert_conforms(response, REGISTER_PATH, "post")
    assert response.json()["error_code"] == "AUTH_EMAIL_ALREADY_EXISTS"


async def test_register_validation_error_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    payload = {"email": EXAMPLE_EMAIL, "password": "short"}
    assert not request_validator(REGISTER_PATH, "post").is_valid(payload)

    response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == 422
    assert_conforms(response, REGISTER_PATH, "post")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


# The API must accept exactly the passwords the spec's `minLength`/`maxLength`/`pattern` accept.
PASSWORD_CASES = [
    pytest.param("Passw0rd", id="8-chars-letter-and-digit"),
    pytest.param("Passw0r", id="7-chars-too-short"),
    pytest.param("a" * 127 + "1", id="128-chars"),
    pytest.param("a" * 128 + "1", id="129-chars-too-long"),
    pytest.param("12345678", id="digits-only"),
    pytest.param("abcdefgh", id="letters-only"),
    pytest.param("with space 1a", id="spaces-allowed"),
    pytest.param("ÄÖÜÄÖÜÄ1", id="non-ascii-letters-only"),
]


@pytest.mark.parametrize("password", PASSWORD_CASES)
async def test_register_password_rules_match_the_spec(
    password: str, client: httpx.AsyncClient
) -> None:
    payload = {"email": EXAMPLE_EMAIL, "password": password}
    spec_accepts = request_validator(REGISTER_PATH, "post").is_valid(payload)

    response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == (201 if spec_accepts else 422)


@pytest.mark.parametrize(
    "email",
    [
        pytest.param("not-an-email", id="no-at-sign"),
        pytest.param("x" * 250 + "@quantis.io", id="over-255-chars"),
    ],
)
async def test_register_rejects_emails_the_spec_rejects(
    email: str, client: httpx.AsyncClient
) -> None:
    payload = {"email": email, "password": EXAMPLE_PASSWORD}
    assert not request_validator(REGISTER_PATH, "post").is_valid(payload)

    response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == 422


# --- POST /api/v1/auth/login ------------------------------------------------------------------


async def test_login_conforms_to_token_response(client: httpx.AsyncClient) -> None:
    credentials = {"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}
    request_validator(LOGIN_PATH, "post").validate(credentials)
    await client.post(REGISTER_PATH, json=credentials)

    response = await client.post(LOGIN_PATH, json=credentials)

    assert response.status_code == 200
    assert_conforms(response, LOGIN_PATH, "post")
    assert response.json()["user"]["is_demo"] is False


async def test_login_failure_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    response = await client.post(
        LOGIN_PATH, json={"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}
    )

    assert response.status_code == 401
    assert_conforms(response, LOGIN_PATH, "post")
    assert response.json()["error_code"] == "AUTH_INVALID_CREDENTIALS"


async def test_login_validation_error_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    payload = {"email": EXAMPLE_EMAIL, "password": ""}
    assert not request_validator(LOGIN_PATH, "post").is_valid(payload)

    response = await client.post(LOGIN_PATH, json=payload)

    assert response.status_code == 422
    assert_conforms(response, LOGIN_PATH, "post")


# --- T039a: rate limiting and the lenient login e-mail ----------------------------------------


async def test_register_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REGISTER_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    payload = {"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(db_session)), base_url="http://test"
    ) as client:
        assert (await client.post(REGISTER_PATH, json=payload)).status_code == 201
        response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == 429
    assert_conforms(response, REGISTER_PATH, "post")
    assert response.json()["error_code"] == "AUTH_RATE_LIMITED"


async def test_login_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOGIN_RATE_LIMIT_PER_MINUTE", "1")
    get_settings.cache_clear()
    payload = {"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(db_session)), base_url="http://test"
    ) as client:
        assert (await client.post(LOGIN_PATH, json=payload)).status_code == 401
        response = await client.post(LOGIN_PATH, json=payload)

    assert response.status_code == 429
    assert_conforms(response, LOGIN_PATH, "post")
    assert response.json()["error_code"] == "AUTH_RATE_LIMITED"


@pytest.mark.parametrize("path", [REGISTER_PATH, LOGIN_PATH])
async def test_saturated_password_pool_429_conforms_to_the_spec(
    path: str, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PASSWORD_OP_TIMEOUT_SECONDS", "0.1")
    get_settings.cache_clear()
    release = threading.Event()

    def blocked_verify(password: str, hashed_password: str) -> bool:
        release.wait(timeout=10)
        return False

    monkeypatch.setattr(auth_service, "verify_password", blocked_verify)
    holders = [
        asyncio.create_task(auth_service.verify_credentials(None, EXAMPLE_PASSWORD))
        for _ in range(2)
    ]
    await asyncio.sleep(0.05)  # both Argon2id slots are now taken

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=build_app(db_session)), base_url="http://test"
        ) as client:
            response = await client.post(
                path, json={"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}
            )
    finally:
        release.set()
        await asyncio.gather(*holders, return_exceptions=True)

    assert response.status_code == 429
    assert_conforms(response, path, "post")
    assert response.headers["Retry-After"] == "5"
    assert response.json()["error_code"] == "AUTH_RATE_LIMITED"


# The API must accept exactly the login e-mails the spec's `pattern`/`maxLength` accept; every
# accepted one reaches credential verification (401 for an unknown account), every other is a 422.
LOGIN_EMAIL_CASES = [
    pytest.param("demo-1234@demo.quantis.local", id="demo-local-domain"),
    pytest.param("a@b", id="dotless-domain"),
    pytest.param("x" * 64 + "@quantis.io", id="64-char-local-part"),
    pytest.param("x" * 65 + "@quantis.io", id="65-char-local-part"),
    pytest.param("a" * 64 + "@" + "b" * 187 + ".io", id="255-chars"),
    pytest.param("a" * 64 + "@" + "b" * 188 + ".io", id="256-chars"),
    pytest.param("two@@quantis.io", id="two-at-signs"),
    pytest.param("no-at-sign", id="no-at-sign"),
    pytest.param("a b@quantis.io", id="space-in-local-part"),
    pytest.param("a@quantis io", id="space-in-domain"),
]


@pytest.mark.parametrize("email", LOGIN_EMAIL_CASES)
async def test_login_email_rules_match_the_spec(email: str, client: httpx.AsyncClient) -> None:
    payload = {"email": email, "password": EXAMPLE_PASSWORD}
    spec_accepts = request_validator(LOGIN_PATH, "post").is_valid(payload)

    response = await client.post(LOGIN_PATH, json=payload)

    assert response.status_code == (401 if spec_accepts else 422)


def test_the_spec_declares_the_lenient_login_email_without_an_email_format() -> None:
    schema = SPEC["components"]["schemas"]["UserLoginRequest"]["properties"]["email"]

    assert schema["pattern"] == r"^[^@\s]{1,64}@[^@\s]+$"
    assert schema["maxLength"] == 255
    assert "format" not in schema


# --- US3: POST /api/v1/auth/refresh and POST /api/v1/auth/logout (T040) -----------------------


async def sign_in(client: httpx.AsyncClient) -> dict[str, Any]:
    credentials = {"email": EXAMPLE_EMAIL, "password": EXAMPLE_PASSWORD}
    await client.post(REGISTER_PATH, json=credentials)
    body: dict[str, Any] = (await client.post(LOGIN_PATH, json=credentials)).json()
    return body


async def test_refresh_conforms_to_token_response(client: httpx.AsyncClient) -> None:
    session = await sign_in(client)
    payload = {"refresh_token": session["refresh_token"]}
    request_validator(REFRESH_PATH, "post").validate(payload)

    response = await client.post(REFRESH_PATH, json=payload)

    assert response.status_code == 200
    assert_conforms(response, REFRESH_PATH, "post")
    assert response.json()["refresh_token"] != session["refresh_token"]


async def test_refresh_replay_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    session = await sign_in(client)
    payload = {"refresh_token": session["refresh_token"]}
    await client.post(REFRESH_PATH, json=payload)

    response = await client.post(REFRESH_PATH, json=payload)

    assert response.status_code == 401
    assert_conforms(response, REFRESH_PATH, "post")
    assert response.json()["error_code"] == "AUTH_TOKEN_REVOKED"


async def test_refresh_with_an_unknown_token_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    payload = {"refresh_token": "u" * 64}
    request_validator(REFRESH_PATH, "post").validate(payload)

    response = await client.post(REFRESH_PATH, json=payload)

    assert response.status_code == 401
    assert_conforms(response, REFRESH_PATH, "post")
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


@pytest.mark.parametrize("path", [REFRESH_PATH, LOGOUT_PATH])
@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({}, id="missing-token"),
        pytest.param({"refresh_token": "short"}, id="under-16-chars"),
        pytest.param({"refresh_token": "r" * 257}, id="over-256-chars"),
        pytest.param({"refresh_token": "r" * 64, "extra": 1}, id="unknown-field"),
    ],
)
async def test_token_requests_the_spec_rejects_get_a_422_error_response(
    path: str, payload: dict[str, Any], client: httpx.AsyncClient
) -> None:
    assert not request_validator(path, "post").is_valid(payload)

    response = await client.post(path, json=payload)

    assert response.status_code == 422
    assert_conforms(response, path, "post")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("length", [16, 256])
async def test_refresh_token_bounds_match_the_spec(length: int, client: httpx.AsyncClient) -> None:
    payload = {"refresh_token": "r" * length}
    assert request_validator(REFRESH_PATH, "post").is_valid(payload)

    response = await client.post(REFRESH_PATH, json=payload)

    assert response.status_code == 401  # well-formed, so it reaches the lookup and is unknown


async def test_logout_conforms_to_message_response(client: httpx.AsyncClient) -> None:
    session = await sign_in(client)
    payload = {"refresh_token": session["refresh_token"]}
    request_validator(LOGOUT_PATH, "post").validate(payload)

    response = await client.post(LOGOUT_PATH, json=payload)

    assert response.status_code == 200
    assert_conforms(response, LOGOUT_PATH, "post")


async def test_logout_with_an_unknown_token_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(LOGOUT_PATH, json={"refresh_token": "u" * 64})

    assert response.status_code == 401
    assert_conforms(response, LOGOUT_PATH, "post")
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


# --- T048: the generated /openapi.json must match the canonical spec ----------------------------

CONTRACT_COPY_PATH = (
    Path(__file__).resolve().parents[3]
    / "specs"
    / "001-auth-and-demo-session"
    / "contracts"
    / "openapi.yaml"
)
HTTP_METHODS = ("get", "post", "put", "patch", "delete")
# Documentation-only keys: FastAPI/Pydantic and the hand-written spec word these differently.
PROSE_KEYS = frozenset({"title", "description", "example", "examples"})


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
        if key not in PROSE_KEYS or key == "properties"
    }
    if "const" in normalized:  # Pydantic's spelling of a one-value enum
        normalized["enum"] = [normalized.pop("const")]
    if "required" in normalized:
        normalized["required"] = sorted(normalized["required"])
    return normalized


def test_the_contract_copy_is_byte_identical_to_the_canonical_spec() -> None:
    assert CONTRACT_COPY_PATH.read_bytes() == SPEC_PATH.read_bytes()


def test_generated_openapi_declares_the_same_operations_as_the_spec() -> None:
    generated = operations(generated_spec())
    documented = operations(SPEC)

    assert set(generated) == set(documented)
    for key, operation in documented.items():
        assert generated[key]["operationId"] == operation["operationId"], key


def test_generated_openapi_documents_the_same_status_codes_as_the_spec() -> None:
    generated = operations(generated_spec())

    for key, operation in operations(SPEC).items():
        assert set(generated[key]["responses"]) == set(operation["responses"]), key


def test_generated_responses_and_requests_use_the_same_schemas_as_the_spec() -> None:
    generated = generated_spec()
    generated_ops = operations(generated)

    def schema_of(content_holder: dict[str, Any]) -> Any:
        return content_holder["content"]["application/json"]["schema"]

    for key, operation in operations(SPEC).items():
        for status_code, response in operation["responses"].items():
            if "content" not in response:
                continue
            actual = schema_of(generated_ops[key]["responses"][status_code])
            assert actual == schema_of(response), (key, status_code)
        if "requestBody" in operation:
            actual = schema_of(generated_ops[key]["requestBody"])
            assert actual == schema_of(operation["requestBody"]), key


def test_generated_component_schemas_match_the_spec_structurally() -> None:
    generated = generated_spec()["components"]["schemas"]
    documented = SPEC["components"]["schemas"]

    assert set(documented) <= set(generated)
    assert set(generated) - set(documented) <= {"ErrorCode"}
    for name, schema in documented.items():
        assert normalize_schema(generated[name], generated) == normalize_schema(
            schema, documented
        ), name


def test_422_maps_to_error_response_and_no_raw_fastapi_validation_schema_remains() -> None:
    generated = generated_spec()
    serialized = yaml.safe_dump(generated)

    assert "HTTPValidationError" not in serialized
    assert "ValidationError" not in generated["components"]["schemas"]
    for key, operation in operations(generated).items():
        if "422" in operation["responses"]:
            schema = operation["responses"]["422"]["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, key


def test_generated_security_scheme_matches_the_spec() -> None:
    generated = generated_spec()["components"].get("securitySchemes", {})

    assert set(generated) == set(SPEC["components"]["securitySchemes"])
    for key, operation in operations(SPEC).items():
        assert operations(generated_spec())[key].get("security") == operation.get("security"), key
