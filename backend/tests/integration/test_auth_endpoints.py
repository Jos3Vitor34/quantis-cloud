"""Integration tests for the demo session endpoints (`POST /auth/demo`, `GET /auth/me`)."""

import hashlib
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.models import RefreshToken, User
from tests.utils import build_app

DEMO_PATH = "/api/v1/auth/demo"
ME_PATH = "/api/v1/auth/me"
DEMO_EMAIL = re.compile(r"^demo-[0-9a-f-]{36}@demo\.quantis\.local$")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def count_rows(db_session: AsyncSession, model: type[User] | type[RefreshToken]) -> int:
    return await db_session.scalar(select(func.count()).select_from(model)) or 0


# --- POST /api/v1/auth/demo -------------------------------------------------------------------


async def test_demo_returns_a_token_response_for_a_demo_user(client: httpx.AsyncClient) -> None:
    response = await client.post(DEMO_PATH)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "refresh_token", "token_type", "expires_in", "user"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"]["is_demo"] is True
    assert DEMO_EMAIL.fullmatch(body["user"]["email"])
    assert "hashed_password" not in body["user"]


async def test_demo_access_token_carries_the_demo_claim(client: httpx.AsyncClient) -> None:
    body = (await client.post(DEMO_PATH)).json()

    claims = decode_access_token(body["access_token"])

    assert claims.is_demo is True
    assert claims.sub == uuid.UUID(body["user"]["id"])
    assert claims.email == body["user"]["email"]
    assert claims.exp - claims.iat == timedelta(minutes=15)


async def test_demo_session_is_provisioned_in_under_three_seconds(
    client: httpx.AsyncClient,
) -> None:
    started = time.perf_counter()
    response = await client.post(DEMO_PATH)
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    assert elapsed < 3


async def test_demo_persists_an_isolated_user_with_a_locked_argon2id_hash(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    first = (await client.post(DEMO_PATH)).json()["user"]
    second = (await client.post(DEMO_PATH)).json()["user"]

    users = (await db_session.scalars(select(User).order_by(User.created_at))).all()
    assert [user.id for user in users] == [uuid.UUID(first["id"]), uuid.UUID(second["id"])]
    assert all(user.is_demo for user in users)
    assert all(user.hashed_password.startswith("$argon2id$") for user in users)
    assert users[0].hashed_password != users[1].hashed_password


async def test_demo_stores_only_the_refresh_token_digest_capped_at_one_hour(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    body = (await client.post(DEMO_PATH)).json()

    user = await db_session.get(User, uuid.UUID(body["user"]["id"]))
    row = (await db_session.scalars(select(RefreshToken))).one()
    assert user is not None
    assert row.user_id == user.id
    assert row.token_hash == hashlib.sha256(body["refresh_token"].encode()).hexdigest()
    assert row.token_hash != body["refresh_token"]
    assert row.expires_at == user.created_at + timedelta(hours=1)
    assert row.revoked_at is None


async def test_the_eleventh_demo_request_is_rate_limited(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    statuses = [(await client.post(DEMO_PATH)).status_code for _ in range(10)]
    response = await client.post(DEMO_PATH)

    assert statuses == [200] * 10
    assert response.status_code == 429
    assert response.json() == {
        "detail": "Too many demo sessions requested. Try again later.",
        "error_code": "AUTH_DEMO_RATE_LIMITED",
    }
    assert 0 < int(response.headers["Retry-After"]) <= 3600
    assert await count_rows(db_session, User) == 10  # the rejected request created nothing


async def test_rate_limit_budgets_are_per_client_ip_behind_cloud_run(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.1"})
        again = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.1, 10.0.0.1"})
        other = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.2"})

    assert (first.status_code, again.status_code, other.status_code) == (200, 429, 200)


async def test_forwarded_header_is_ignored_outside_cloud_run(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.1"})
        spoofed = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.2"})

    assert (first.status_code, spoofed.status_code) == (200, 429)


async def test_rate_limited_requests_never_open_a_database_session(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app = build_app(db_session)
    sessions_opened = 0

    async def counting_session() -> AsyncIterator[AsyncSession]:
        nonlocal sessions_opened
        sessions_opened += 1
        yield db_session

    app.dependency_overrides[get_db_session] = counting_session

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        statuses = [(await client.post(DEMO_PATH)).status_code for _ in range(3)]

    assert statuses == [200, 429, 429]
    assert sessions_opened == 1  # only the admitted request pays for a connection


async def test_each_app_instance_has_its_own_rate_limit_state(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()

    for _ in range(2):
        transport = httpx.ASGITransport(app=build_app(db_session))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.post(DEMO_PATH)).status_code == 200


# --- GET /api/v1/auth/me ----------------------------------------------------------------------


async def test_me_returns_the_demo_profile_for_a_valid_token(client: httpx.AsyncClient) -> None:
    session = (await client.post(DEMO_PATH)).json()

    response = await client.get(ME_PATH, headers=bearer(session["access_token"]))

    assert response.status_code == 200
    assert response.json() == session["user"]
    assert response.json()["is_demo"] is True


async def test_me_rejects_a_demo_session_older_than_one_hour(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    created_at = datetime.now(UTC) - timedelta(hours=1, minutes=1)
    user = User(
        email="demo-old@demo.quantis.local",
        hashed_password="$argon2id$placeholder",
        is_demo=True,
        created_at=created_at,
        updated_at=created_at,
    )
    db_session.add(user)
    await db_session.commit()
    token = create_access_token(user_id=user.id, email=user.email, is_demo=True)

    response = await client.get(ME_PATH, headers=bearer(token))

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_DEMO_SESSION_EXPIRED"
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_me_requires_authentication(client: httpx.AsyncClient) -> None:
    response = await client.get(ME_PATH)

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


# --- POST /api/v1/auth/register ---------------------------------------------------------------

REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
EMAIL = "analyst@quantis.io"
PASSWORD = "Passw0rd1"
INVALID_CREDENTIALS = {
    "detail": "Invalid email or password.",
    "error_code": "AUTH_INVALID_CREDENTIALS",
}


async def register(client: httpx.AsyncClient, email: str = EMAIL) -> httpx.Response:
    return await client.post(REGISTER_PATH, json={"email": email, "password": PASSWORD})


async def login(
    client: httpx.AsyncClient, email: str = EMAIL, password: str = PASSWORD
) -> dict[str, Any]:
    response = await client.post(LOGIN_PATH, json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_register_creates_a_standard_user_with_a_normalized_email(
    client: httpx.AsyncClient,
) -> None:
    response = await register(client, email="  Analyst@Quantis.IO ")

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "email", "is_demo", "created_at", "updated_at"}
    assert body["email"] == "analyst@quantis.io"
    assert body["is_demo"] is False


async def test_register_issues_no_session_tokens(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    response = await register(client)

    assert response.status_code == 201
    assert "access_token" not in response.json()
    assert "refresh_token" not in response.json()
    assert await count_rows(db_session, RefreshToken) == 0


async def test_register_stores_an_argon2id_hash_and_never_the_password(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    response = await register(client)

    user = await db_session.get(User, uuid.UUID(response.json()["id"]))
    assert user is not None
    assert user.is_demo is False
    assert user.hashed_password.startswith("$argon2id$")
    assert PASSWORD not in user.hashed_password
    assert verify_password(PASSWORD, user.hashed_password)
    assert "argon2" not in response.text
    assert "hashed_password" not in response.text


async def test_register_rejects_a_duplicate_email_regardless_of_case_and_padding(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    assert (await register(client)).status_code == 201

    response = await register(client, email=" ANALYST@Quantis.io ")

    assert response.status_code == 409
    assert response.json()["error_code"] == "AUTH_EMAIL_ALREADY_EXISTS"
    assert set(response.json()) == {"detail", "error_code"}
    assert await count_rows(db_session, User) == 1


async def test_a_rejected_duplicate_leaves_the_session_usable(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await register(client)
    assert (await register(client)).status_code == 409

    response = await register(client, email="auditor@quantis.io")

    assert response.status_code == 201
    assert await count_rows(db_session, User) == 2


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("hunter-secret", id="no-digit"),
        pytest.param("12345678", id="no-letter"),
        pytest.param("short1", id="too-short"),
        pytest.param("a" * 128 + "1", id="too-long"),
    ],
)
async def test_register_rejects_weak_passwords_without_echoing_them(
    password: str, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.post(REGISTER_PATH, json={"email": EMAIL, "password": password})

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"
    assert "body.password" in response.json()["detail"]
    assert password not in response.text
    assert await count_rows(db_session, User) == 0


async def test_register_rejects_a_malformed_email(client: httpx.AsyncClient) -> None:
    response = await client.post(REGISTER_PATH, json={"email": "nope", "password": PASSWORD})

    assert response.status_code == 422
    assert "body.email" in response.json()["detail"]


async def test_register_cannot_create_a_demo_user(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    payload = {"email": EMAIL, "password": PASSWORD, "is_demo": True}

    response = await client.post(REGISTER_PATH, json=payload)

    assert response.status_code == 422
    assert await count_rows(db_session, User) == 0


# --- POST /api/v1/auth/login ------------------------------------------------------------------


async def test_login_returns_tokens_for_the_registered_user(client: httpx.AsyncClient) -> None:
    registered = (await register(client)).json()

    body = await login(client, email=" ANALYST@QUANTIS.IO ")

    assert set(body) == {"access_token", "refresh_token", "token_type", "expires_in", "user"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"] == registered
    assert body["user"]["is_demo"] is False


async def test_login_access_token_is_a_15_minute_standard_user_token(
    client: httpx.AsyncClient,
) -> None:
    registered = (await register(client)).json()

    claims = decode_access_token((await login(client))["access_token"])

    assert claims.is_demo is False
    assert claims.sub == uuid.UUID(registered["id"])
    assert claims.email == EMAIL
    assert claims.exp - claims.iat == timedelta(minutes=15)


async def test_login_stores_only_a_digest_of_a_seven_day_refresh_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    registered = (await register(client)).json()

    body = await login(client)

    row = (await db_session.scalars(select(RefreshToken))).one()
    assert row.user_id == uuid.UUID(registered["id"])
    assert row.token_hash == hashlib.sha256(body["refresh_token"].encode()).hexdigest()
    assert row.revoked_at is None
    expected_expiry = datetime.now(UTC) + timedelta(days=7)
    assert abs(row.expires_at - expected_expiry) < timedelta(minutes=1)


async def test_the_login_access_token_opens_the_profile_endpoint(client: httpx.AsyncClient) -> None:
    await register(client)
    body = await login(client)

    response = await client.get(ME_PATH, headers=bearer(body["access_token"]))

    assert response.status_code == 200
    assert response.json() == body["user"]


async def test_every_login_issues_a_fresh_refresh_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await register(client)

    first, second = await login(client), await login(client)

    assert first["refresh_token"] != second["refresh_token"]
    assert await count_rows(db_session, RefreshToken) == 2


async def test_login_failures_are_indistinguishable(client: httpx.AsyncClient) -> None:
    await register(client)
    demo = (await client.post(DEMO_PATH)).json()["user"]
    attempts = {
        "unknown e-mail": {"email": "ghost@quantis.io", "password": PASSWORD},
        "wrong password": {"email": EMAIL, "password": "Wr0ngPassword"},
        "demo account": {"email": demo["email"], "password": PASSWORD},
    }

    responses = {
        name: await client.post(LOGIN_PATH, json=payload) for name, payload in attempts.items()
    }

    assert {name: r.status_code for name, r in responses.items()} == dict.fromkeys(attempts, 401)
    assert {name: r.json() for name, r in responses.items()} == dict.fromkeys(
        attempts, INVALID_CREDENTIALS
    )


async def test_a_demo_account_cannot_log_in_even_with_its_real_password(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        User(
            email="demo-known@demo.quantis.local",
            hashed_password=hash_password(PASSWORD),
            is_demo=True,
        )
    )
    await db_session.commit()

    response = await client.post(
        LOGIN_PATH, json={"email": "demo-known@demo.quantis.local", "password": PASSWORD}
    )

    assert response.status_code == 401
    assert response.json() == INVALID_CREDENTIALS


async def test_failed_logins_issue_no_refresh_tokens(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await register(client)

    wrong_password = await client.post(
        LOGIN_PATH, json={"email": EMAIL, "password": "Wr0ngPassword"}
    )
    unknown_email = await client.post(
        LOGIN_PATH, json={"email": "ghost@quantis.io", "password": PASSWORD}
    )

    assert (wrong_password.status_code, unknown_email.status_code) == (401, 401)
    assert await count_rows(db_session, RefreshToken) == 0


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        pytest.param({"email": EMAIL}, "body.password", id="missing-password"),
        pytest.param({"email": EMAIL, "password": ""}, "body.password", id="empty-password"),
        pytest.param({"email": "nope", "password": PASSWORD}, "body.email", id="malformed-email"),
    ],
)
async def test_login_rejects_invalid_requests_with_422(
    payload: dict[str, str], field: str, client: httpx.AsyncClient
) -> None:
    response = await client.post(LOGIN_PATH, json=payload)

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"
    assert field in response.json()["detail"]
