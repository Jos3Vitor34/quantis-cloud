"""Integration tests for the demo session endpoints (`POST /auth/demo`, `GET /auth/me`)."""

import asyncio
import contextlib
import hashlib
import re
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.rate_limit import SlidingWindowRateLimiter, hash_account_key, hash_client_ip
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.models import RefreshToken, User
from app.services import auth_service
from tests.utils import SecurityLog, build_app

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
        again = await client.post(
            DEMO_PATH, headers={"X-Forwarded-For": "203.0.113.66, 198.51.100.1"}
        )
        other = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.2"})

    assert (first.status_code, again.status_code, other.status_code) == (200, 429, 200)


async def test_a_spoofed_leftmost_forwarded_entry_does_not_reset_the_budget(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.post(DEMO_PATH, headers={"X-Forwarded-For": "198.51.100.1"})
        spoofed = await client.post(
            DEMO_PATH, headers={"X-Forwarded-For": "10.9.9.9, 198.51.100.1"}
        )

    assert (first.status_code, spoofed.status_code) == (200, 429)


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


@pytest.mark.parametrize("path", [LOGIN_PATH, REGISTER_PATH])
async def test_a_nul_character_in_the_email_is_a_422(client: httpx.AsyncClient, path: str) -> None:
    # PostgreSQL cannot compare it, so the login lookup used to surface as a 500.
    response = await client.post(path, json={"email": "a\x00b@quantis.io", "password": PASSWORD})

    assert response.status_code == 422
    assert response.json() == {
        "detail": "body.email: Invalid value.",
        "error_code": "VALIDATION_ERROR",
    }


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


# --- T039a: rate limiting, password-pool saturation and sanitized validation errors -----------


def configure(monkeypatch: pytest.MonkeyPatch, **settings: str) -> None:
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()


def client_for(db_session: AsyncSession, app: FastAPI | None = None) -> httpx.AsyncClient:
    """A client on a fresh app, so settings changed by the test are the ones it is built with."""
    transport = httpx.ASGITransport(app=app or build_app(db_session))
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def attempt_login(
    client: httpx.AsyncClient, email: str = EMAIL, password: str = PASSWORD, **headers: str
) -> httpx.Response:
    return await client.post(
        LOGIN_PATH, json={"email": email, "password": password}, headers=headers
    )


async def test_the_registration_budget_is_per_client_and_hour(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, REGISTER_RATE_LIMIT_PER_HOUR="2")

    async with client_for(db_session) as client:
        first = await register(client, "one@quantis.io")
        second = await register(client, "two@quantis.io")
        third = await register(client, "three@quantis.io")

    assert (first.status_code, second.status_code, third.status_code) == (201, 201, 429)
    assert third.json() == {
        "detail": "Too many registration attempts. Try again later.",
        "error_code": "AUTH_RATE_LIMITED",
    }
    assert 0 < int(third.headers["Retry-After"]) <= 3600
    assert await count_rows(db_session, User) == 2  # the rejected request created nothing


async def test_the_login_budget_counts_every_attempt_and_lasts_one_minute(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, LOGIN_RATE_LIMIT_PER_MINUTE="3")

    async with client_for(db_session) as client:
        await register(client)
        wrong = await attempt_login(client, password="Wr0ngPassword")
        unknown = await attempt_login(client, email="ghost@quantis.io")
        right = await attempt_login(client)
        # Even the correct password is refused once the budget is spent: no guessing oracle.
        limited = await attempt_login(client)

    assert [r.status_code for r in (wrong, unknown, right, limited)] == [401, 401, 200, 429]
    assert limited.json() == {
        "detail": "Too many sign-in attempts. Try again later.",
        "error_code": "AUTH_RATE_LIMITED",
    }
    assert 0 < int(limited.headers["Retry-After"]) <= 60


async def test_each_endpoint_has_its_own_budget(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, LOGIN_RATE_LIMIT_PER_MINUTE="1", REGISTER_RATE_LIMIT_PER_HOUR="1")

    async with client_for(db_session) as client:
        logins = [(await attempt_login(client)).status_code for _ in range(2)]
        registered = await register(client)
        demo = await client.post(DEMO_PATH)

    assert logins == [401, 429]
    assert registered.status_code == 201
    assert demo.status_code == 200


@pytest.mark.parametrize(
    ("path", "setting"),
    [
        pytest.param(REGISTER_PATH, "REGISTER_RATE_LIMIT_PER_HOUR", id="register"),
        pytest.param(LOGIN_PATH, "LOGIN_RATE_LIMIT_PER_MINUTE", id="login"),
        pytest.param("/api/v1/auth/refresh", "REFRESH_RATE_LIMIT_PER_HOUR", id="refresh"),
    ],
)
async def test_budgets_are_per_client_ip_behind_cloud_run(
    path: str, setting: str, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging", **{setting: "1"})
    payload = {"email": EMAIL, "password": PASSWORD}
    if path.endswith("/refresh"):
        payload = {"refresh_token": "x" * 64}

    async with client_for(db_session) as client:
        first = await client.post(path, json=payload, headers={"X-Forwarded-For": "198.51.100.1"})
        again = await client.post(
            path, json=payload, headers={"X-Forwarded-For": "203.0.113.66, 198.51.100.1"}
        )
        other = await client.post(path, json=payload, headers={"X-Forwarded-For": "198.51.100.2"})

    assert first.status_code != 429
    assert again.status_code == 429
    assert other.status_code != 429


async def test_rotating_ipv6_addresses_in_one_64_network_does_not_reset_the_login_budget(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging")

    async with client_for(db_session) as client:
        # A different account each time, so only the network's budget is at stake.
        rotated = [
            await attempt_login(
                client,
                email=f"ghost-{index}@quantis.io",
                **{"X-Forwarded-For": f"2001:db8:abcd:12::{index:x}"},
            )
            for index in range(1, 51)
        ]
        neighbour = await attempt_login(client, **{"X-Forwarded-For": "2001:db8:abcd:13::1"})

    assert [r.status_code for r in rotated] == [401] * 10 + [429] * 40
    assert rotated[-1].json()["error_code"] == "AUTH_RATE_LIMITED"
    assert 0 < int(rotated[-1].headers["Retry-After"]) <= 60
    assert neighbour.status_code == 401


@pytest.mark.parametrize(
    ("path", "setting"),
    [
        pytest.param(DEMO_PATH, "DEMO_RATE_LIMIT_PER_HOUR", id="demo"),
        pytest.param(REGISTER_PATH, "REGISTER_RATE_LIMIT_PER_HOUR", id="register"),
        pytest.param("/api/v1/auth/refresh", "REFRESH_RATE_LIMIT_PER_HOUR", id="refresh"),
    ],
)
@pytest.mark.parametrize(
    ("first", "same_client", "other_client"),
    [
        pytest.param(
            "2001:db8:abcd:12::1", "2001:db8:abcd:12::2", "2001:db8:abcd:13::1", id="ipv6-64"
        ),
        pytest.param(
            "198.51.100.1", "::ffff:198.51.100.1", "::ffff:198.51.100.2", id="ipv4-mapped"
        ),
    ],
)
async def test_the_other_auth_budgets_are_per_network_too(
    first: str,
    same_client: str,
    other_client: str,
    path: str,
    setting: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure(monkeypatch, ENV="staging", **{setting: "1"})
    payload = {"email": EMAIL, "password": PASSWORD}
    if path.endswith("/refresh"):
        payload = {"refresh_token": "x" * 64}

    async with client_for(db_session) as client:
        statuses = [
            (await client.post(path, json=payload, headers={"X-Forwarded-For": ip})).status_code
            for ip in (first, same_client, other_client)
        ]

    assert statuses[0] != 429
    assert statuses[1] == 429
    assert statuses[2] != 429


async def test_malformed_login_requests_still_spend_the_budget(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The limiter runs before body validation, so garbage floods are throttled too.
    configure(monkeypatch, LOGIN_RATE_LIMIT_PER_MINUTE="1")

    async with client_for(db_session) as client:
        malformed = await client.post(LOGIN_PATH, json={"email": "nope", "password": PASSWORD})
        next_attempt = await attempt_login(client)

    assert (malformed.status_code, next_attempt.status_code) == (422, 429)


async def test_rate_limited_logins_never_open_a_database_session(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, LOGIN_RATE_LIMIT_PER_MINUTE="1")
    app = build_app(db_session)
    sessions_opened = 0

    async def counting_session() -> AsyncIterator[AsyncSession]:
        nonlocal sessions_opened
        sessions_opened += 1
        yield db_session

    app.dependency_overrides[get_db_session] = counting_session

    async with client_for(db_session, app) as client:
        statuses = [(await attempt_login(client)).status_code for _ in range(3)]

    assert statuses == [401, 429, 429]
    assert sessions_opened == 1


@contextlib.asynccontextmanager
async def saturated_password_pool(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Both Argon2id slots are held by operations that block until the context exits."""
    release = threading.Event()

    def blocked_verify(password: str, hashed_password: str) -> bool:
        release.wait(timeout=10)
        return False

    monkeypatch.setattr(auth_service, "verify_password", blocked_verify)
    holders = [
        asyncio.create_task(auth_service.verify_credentials(None, PASSWORD)) for _ in range(2)
    ]
    await asyncio.sleep(0.05)  # both are now inside their worker threads
    try:
        yield
    finally:
        release.set()
        await asyncio.gather(*holders, return_exceptions=True)


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        pytest.param(REGISTER_PATH, {"email": EMAIL, "password": PASSWORD}, id="register"),
        pytest.param(LOGIN_PATH, {"email": EMAIL, "password": PASSWORD}, id="login"),
        pytest.param(DEMO_PATH, None, id="demo"),
    ],
)
async def test_a_saturated_password_pool_answers_429_with_a_five_second_retry(
    path: str,
    payload: dict[str, str] | None,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure(monkeypatch, PASSWORD_OP_TIMEOUT_SECONDS="0.1")

    async with client_for(db_session) as client, saturated_password_pool(monkeypatch):
        response = await client.post(path, json=payload)

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "5"
    assert response.json() == {
        "detail": "The server is busy. Try again later.",
        "error_code": "AUTH_RATE_LIMITED",
    }
    assert await count_rows(db_session, User) == 0
    assert await count_rows(db_session, RefreshToken) == 0


# --- feature 007: failed sign-ins per account --------------------------------------------------

WRONG_PASSWORD = "Wr0ngPassword"
TOO_MANY_SIGN_INS = {
    "detail": "Too many sign-in attempts. Try again later.",
    "error_code": "AUTH_RATE_LIMITED",
}


def network(index: int) -> dict[str, str]:
    """A client network of its own: IPv4 addresses and IPv6 /64 prefixes in turn."""
    ip = f"198.51.100.{index}" if index % 2 else f"2001:db8:abcd:{index:x}::1"
    return {"X-Forwarded-For": ip}


@contextlib.contextmanager
def counted_work(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Every SQL statement sent and every password verified inside the block."""
    work: list[str] = []

    def counting_verify(password: str, hashed_password: str) -> bool:
        work.append("argon2id")
        return verify_password(password, hashed_password)

    def on_statement(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        work.append(statement)

    assert isinstance(db_session.bind, AsyncConnection)
    connection = db_session.bind.sync_connection
    event.listen(connection, "before_cursor_execute", on_statement)
    try:
        with monkeypatch.context() as patched:
            patched.setattr(auth_service, "verify_password", counting_verify)
            yield work
    finally:
        event.remove(connection, "before_cursor_execute", on_statement)


async def test_ten_failures_from_ten_networks_close_the_account_to_every_network(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging")
    spellings = [EMAIL, "  Analyst@Quantis.IO ", "ANALYST@QUANTIS.IO"]

    async with client_for(db_session) as client:
        await register(client)
        failures = [
            await attempt_login(
                client, email=spellings[index % 3], password=WRONG_PASSWORD, **network(index)
            )
            for index in range(1, 11)
        ]
        with counted_work(db_session, monkeypatch) as work:
            # Even the right password: the refusal must not tell a guess apart.
            refused = await attempt_login(client, **network(11))
        other_account = await attempt_login(client, email="ghost@quantis.io", **network(11))

    assert [r.status_code for r in failures] == [401] * 10
    assert refused.status_code == 429
    assert refused.json() == TOO_MANY_SIGN_INS
    assert 0 < int(refused.headers["Retry-After"]) <= 900
    assert work == []
    assert other_account.status_code == 401


async def test_an_admitted_sign_in_is_seen_by_the_work_counter(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Proves the empty list above means something.
    async with client_for(db_session) as client:
        with counted_work(db_session, monkeypatch) as work:
            await attempt_login(client)

    assert work.count("argon2id") == 1
    assert any("FROM users" in statement for statement in work)


async def test_refused_sign_ins_do_not_extend_the_account_lockout(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging")
    now = 0.0
    app = build_app(db_session)
    app.state.login_account_rate_limiter = SlidingWindowRateLimiter(
        limit=2, window_seconds=900, clock=lambda: now
    )

    async with client_for(db_session, app) as client:
        for index in (1, 2):
            await attempt_login(client, **network(index))
        waits = []
        for now in (300.0, 600.0, 899.5):  # noqa: B007 - read by the limiter's clock
            waits.append((await attempt_login(client, **network(3))).headers["Retry-After"])
        now = 900.0
        reopened = await attempt_login(client, **network(3))

    assert waits == ["600", "300", "1"]
    assert reopened.status_code == 401


async def test_a_successful_sign_in_clears_the_failures_of_the_account(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging", LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW="2")

    async with client_for(db_session) as client:
        await register(client)
        attempts = [WRONG_PASSWORD, PASSWORD, WRONG_PASSWORD, PASSWORD, WRONG_PASSWORD]
        mixed = [
            (await attempt_login(client, password=password, **network(index))).status_code
            for index, password in enumerate(attempts, start=1)
        ]
        valid = [
            (await attempt_login(client, **network(index))).status_code for index in range(6, 12)
        ]

    assert mixed == [401, 200, 401, 200, 401]
    assert valid == [200] * 6  # successes never count


async def test_every_kind_of_account_is_throttled_alike(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging", LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW="3")

    async with client_for(db_session) as client:
        await register(client)
        demo = (await client.post(DEMO_PATH)).json()["user"]["email"]
        answers = {}
        for start, email in ((1, EMAIL), (11, "ghost@quantis.io"), (21, demo)):
            responses = [
                await attempt_login(
                    client, email=email, password=WRONG_PASSWORD, **network(start + index)
                )
                for index in range(4)
            ]
            answers[email] = [(r.status_code, r.json()) for r in responses]

    assert answers[EMAIL] == [(401, INVALID_CREDENTIALS)] * 3 + [(429, TOO_MANY_SIGN_INS)]
    assert answers["ghost@quantis.io"] == answers[EMAIL]
    assert answers[demo] == answers[EMAIL]


async def test_only_wrong_credentials_count_against_the_account(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(
        monkeypatch,
        ENV="staging",
        LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW="1",
        PASSWORD_OP_TIMEOUT_SECONDS="0.1",
    )

    async with client_for(db_session) as client:
        malformed = await attempt_login(client, password="", **network(1))
        async with saturated_password_pool(monkeypatch):
            busy = await attempt_login(client, **network(2))
        next_attempt = await attempt_login(client, **network(3))

    assert (malformed.status_code, busy.status_code) == (422, 429)
    assert next_attempt.status_code == 401


# --- T039a: 422 details never echo the validation regex ---------------------------------------


LETTER_AND_NUMBER_RULE = "body.password: Must contain at least one letter and one number."


@pytest.mark.parametrize(
    ("password", "expected_detail"),
    [
        pytest.param("hunter-secret", LETTER_AND_NUMBER_RULE, id="no-digit"),
        pytest.param("12345678", LETTER_AND_NUMBER_RULE, id="no-letter"),
        # Pydantic stops at the first failing constraint, so the length rule wins here.
        pytest.param(
            "short", "body.password: String should have at least 8 characters", id="too-short"
        ),
    ],
)
async def test_a_weak_password_422_explains_the_rule_without_the_regex(
    password: str, expected_detail: str, client: httpx.AsyncClient
) -> None:
    response = await client.post(REGISTER_PATH, json={"email": EMAIL, "password": password})

    assert response.status_code == 422
    assert response.json() == {"detail": expected_detail, "error_code": "VALIDATION_ERROR"}
    assert "(?=" not in response.text
    assert password not in response.text


async def test_a_malformed_login_email_422_says_so_without_the_regex(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(LOGIN_PATH, json={"email": "nope", "password": PASSWORD})

    assert response.status_code == 422
    assert response.json() == {
        "detail": "body.email: Enter a valid email address.",
        "error_code": "VALIDATION_ERROR",
    }


async def test_a_demo_address_with_the_wrong_password_reaches_credential_verification(
    client: httpx.AsyncClient,
) -> None:
    demo = (await client.post(DEMO_PATH)).json()["user"]

    response = await attempt_login(client, email=demo["email"], password="Wr0ngPassword")

    assert response.status_code == 401
    assert response.json() == INVALID_CREDENTIALS


# --- US3: POST /api/v1/auth/refresh and POST /api/v1/auth/logout (T042) -----------------------

REFRESH_PATH = "/api/v1/auth/refresh"
LOGOUT_PATH = "/api/v1/auth/logout"
LOGGED_OUT = {"message": "Session terminated successfully."}


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def registered_login(client: httpx.AsyncClient) -> dict[str, Any]:
    await register(client)
    return await login(client)


async def refresh_with(client: httpx.AsyncClient, token: str) -> httpx.Response:
    return await client.post(REFRESH_PATH, json={"refresh_token": token})


async def logout_with(client: httpx.AsyncClient, token: str) -> httpx.Response:
    return await client.post(LOGOUT_PATH, json={"refresh_token": token})


async def test_refresh_rotates_the_token_pair(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)

    response = await refresh_with(client, session["refresh_token"])

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "refresh_token", "token_type", "expires_in", "user"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"] == session["user"]
    assert body["refresh_token"] != session["refresh_token"]
    assert body["access_token"] != session["access_token"]


async def test_the_refreshed_access_token_opens_the_profile_endpoint(
    client: httpx.AsyncClient,
) -> None:
    session = await registered_login(client)
    body = (await refresh_with(client, session["refresh_token"])).json()

    response = await client.get(ME_PATH, headers=bearer(body["access_token"]))

    assert response.status_code == 200
    assert response.json() == session["user"]


async def test_a_renewal_loop_stops_at_the_hourly_budget(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every renewal inserts a row that is kept for days: unlimited, one session could fill the
    # database.
    configure(monkeypatch, REFRESH_RATE_LIMIT_PER_HOUR="2")

    async with client_for(db_session) as client:
        token = (await registered_login(client))["refresh_token"]
        for _ in range(2):
            renewed = await refresh_with(client, token)
            assert renewed.status_code == 200
            token = renewed.json()["refresh_token"]
        refused = await refresh_with(client, token)

        assert refused.status_code == 429
        assert refused.json() == {
            "detail": "Too many session renewals. Try again later.",
            "error_code": "AUTH_RATE_LIMITED",
        }
        assert 0 < int(refused.headers["Retry-After"]) <= 3600
        assert await count_rows(db_session, RefreshToken) == 3  # the login and two renewals
        # The refusal did not spend the token, and signing out is never refused: a visitor who
        # leaves must not leave a valid token behind.
        for _ in range(3):
            assert (await logout_with(client, token)).status_code == 200


async def test_refresh_needs_no_access_token(client: httpx.AsyncClient) -> None:
    # The access token has usually expired by the time a client refreshes.
    session = await registered_login(client)

    response = await client.post(
        REFRESH_PATH,
        json={"refresh_token": session["refresh_token"]},
        headers=bearer("not-a-valid-access-token"),
    )

    assert response.status_code == 200


async def test_refresh_revokes_the_used_token_in_the_database(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)

    body = (await refresh_with(client, session["refresh_token"])).json()

    rows = {row.token_hash: row for row in (await db_session.scalars(select(RefreshToken))).all()}
    assert len(rows) == 2
    assert rows[digest(session["refresh_token"])].revoked_at is not None
    assert rows[digest(body["refresh_token"])].revoked_at is None


async def test_a_rotated_refresh_token_is_rejected_on_replay(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    assert (await refresh_with(client, session["refresh_token"])).status_code == 200

    response = await refresh_with(client, session["refresh_token"])

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Refresh token has been revoked.",
        "error_code": "AUTH_TOKEN_REVOKED",
    }


async def test_a_replay_issues_no_new_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)
    await refresh_with(client, session["refresh_token"])
    await refresh_with(client, session["refresh_token"])

    assert await count_rows(db_session, RefreshToken) == 2


async def test_a_replay_ends_the_renewed_session_but_not_another_sign_in(
    client: httpx.AsyncClient,
) -> None:
    laptop = await registered_login(client)
    phone = await login(client)
    renewed = (await refresh_with(client, laptop["refresh_token"])).json()

    await refresh_with(client, laptop["refresh_token"])

    refused = await refresh_with(client, renewed["refresh_token"])
    assert refused.status_code == 401
    assert refused.json()["error_code"] == "AUTH_TOKEN_REVOKED"
    assert (await refresh_with(client, phone["refresh_token"])).status_code == 200


async def test_a_sign_in_starts_a_session_of_thirty_days(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)

    row = (await db_session.scalars(select(RefreshToken))).one()
    assert row.token_hash == digest(session["refresh_token"])
    assert row.family_id is not None
    assert row.session_expires_at is not None
    assert row.session_expires_at - row.expires_at == timedelta(days=23)


async def test_a_demo_session_is_one_family_that_ends_with_its_hour(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    demo = (await client.post(DEMO_PATH)).json()

    row = (await db_session.scalars(select(RefreshToken))).one()
    user = await db_session.get(User, uuid.UUID(demo["user"]["id"]))
    assert user is not None
    assert row.family_id is not None
    assert row.session_expires_at == user.created_at + timedelta(hours=1)


async def test_refresh_rejects_an_unknown_token(client: httpx.AsyncClient) -> None:
    response = await refresh_with(client, "u" * 64)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Refresh token is invalid.",
        "error_code": "AUTH_TOKEN_INVALID",
    }


async def test_refresh_rejects_an_expired_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)
    row = (await db_session.scalars(select(RefreshToken))).one()
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()

    response = await refresh_with(client, session["refresh_token"])

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Refresh token has expired.",
        "error_code": "AUTH_TOKEN_EXPIRED",
    }


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({}, id="missing-token"),
        pytest.param({"refresh_token": "short"}, id="too-short"),
        pytest.param({"refresh_token": "r" * 257}, id="too-long"),
        pytest.param({"refresh_token": "r" * 64, "is_demo": True}, id="unknown-field"),
    ],
)
@pytest.mark.parametrize("path", [REFRESH_PATH, LOGOUT_PATH])
async def test_token_requests_with_an_invalid_body_get_a_422(
    path: str, payload: dict[str, Any], client: httpx.AsyncClient
) -> None:
    response = await client.post(path, json=payload)

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"


async def test_a_demo_session_can_be_refreshed(client: httpx.AsyncClient) -> None:
    demo = (await client.post(DEMO_PATH)).json()

    response = await refresh_with(client, demo["refresh_token"])

    assert response.status_code == 200
    body = response.json()
    assert body["user"] == demo["user"]
    assert body["user"]["is_demo"] is True
    assert decode_access_token(body["access_token"]).is_demo is True
    assert body["refresh_token"] != demo["refresh_token"]


async def test_a_refreshed_demo_token_still_ends_with_the_one_hour_session(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    demo = (await client.post(DEMO_PATH)).json()
    user = await db_session.get(User, uuid.UUID(demo["user"]["id"]))
    assert user is not None

    body = (await refresh_with(client, demo["refresh_token"])).json()

    new = (
        await db_session.scalars(
            select(RefreshToken).where(RefreshToken.token_hash == digest(body["refresh_token"]))
        )
    ).one()
    assert new.expires_at == user.created_at + timedelta(hours=1)


async def backdate_user(db_session: AsyncSession, user_id: str, age: timedelta) -> None:
    user = await db_session.get(User, uuid.UUID(user_id))
    assert user is not None
    user.created_at = datetime.now(UTC) - age
    await db_session.commit()


async def test_a_demo_session_older_than_one_hour_cannot_be_refreshed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    demo = (await client.post(DEMO_PATH)).json()
    await backdate_user(db_session, demo["user"]["id"], timedelta(hours=1, seconds=1))

    response = await refresh_with(client, demo["refresh_token"])

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Demo session has expired.",
        "error_code": "AUTH_DEMO_SESSION_EXPIRED",
    }
    assert await count_rows(db_session, RefreshToken) == 1


async def test_a_demo_session_just_inside_the_hour_can_still_be_refreshed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    demo = (await client.post(DEMO_PATH)).json()
    await backdate_user(db_session, demo["user"]["id"], timedelta(minutes=59, seconds=50))
    # The token row was issued before the backdating, so it still expires an hour from now.

    response = await refresh_with(client, demo["refresh_token"])

    assert response.status_code == 200
    assert 0 < response.json()["expires_in"] <= 10  # clamped to what is left of the hour


async def test_logout_revokes_the_refresh_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)

    response = await logout_with(client, session["refresh_token"])

    assert response.status_code == 200
    assert response.json() == LOGGED_OUT
    row = (await db_session.scalars(select(RefreshToken))).one()
    assert row.revoked_at is not None


async def test_a_logged_out_session_cannot_be_refreshed(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    await logout_with(client, session["refresh_token"])

    response = await refresh_with(client, session["refresh_token"])

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_REVOKED"


async def test_logout_rejects_an_unknown_token(client: httpx.AsyncClient) -> None:
    response = await logout_with(client, "u" * 64)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Refresh token is invalid.",
        "error_code": "AUTH_TOKEN_INVALID",
    }


async def test_logging_out_twice_is_harmless(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    await logout_with(client, session["refresh_token"])

    response = await logout_with(client, session["refresh_token"])

    assert response.status_code == 200
    assert response.json() == LOGGED_OUT


async def test_logout_ends_only_that_session(client: httpx.AsyncClient) -> None:
    await register(client)
    first, second = await login(client), await login(client)

    await logout_with(client, first["refresh_token"])

    assert (await refresh_with(client, first["refresh_token"])).status_code == 401
    assert (await refresh_with(client, second["refresh_token"])).status_code == 200


async def test_a_demo_session_can_log_out(client: httpx.AsyncClient) -> None:
    demo = (await client.post(DEMO_PATH)).json()

    assert (await logout_with(client, demo["refresh_token"])).json() == LOGGED_OUT
    assert (await refresh_with(client, demo["refresh_token"])).status_code == 401


# --- feature 008: POST /api/v1/auth/logout-all (T008) -------------------------------------------

LOGOUT_ALL_PATH = "/api/v1/auth/logout-all"
LOGGED_OUT_EVERYWHERE = {"message": "All sessions terminated successfully."}


async def logout_everywhere(client: httpx.AsyncClient, session: dict[str, Any]) -> httpx.Response:
    return await client.post(LOGOUT_ALL_PATH, headers=bearer(session["access_token"]))


async def error_codes_of(client: httpx.AsyncClient, session: dict[str, Any]) -> list[str | None]:
    """What the session's access and refresh tokens are refused with, or None for a good one."""
    answers = [
        await client.get(ME_PATH, headers=bearer(session["access_token"])),
        await refresh_with(client, session["refresh_token"]),
    ]
    return [answer.json().get("error_code") for answer in answers]


async def test_logout_all_ends_every_session_of_the_user_at_once(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    laptop = await registered_login(client)
    phone = await login(client)
    tablet = await login(client)
    renewed = (await refresh_with(client, tablet["refresh_token"])).json()

    response = await logout_everywhere(client, laptop)

    assert response.status_code == 200
    assert response.json() == LOGGED_OUT_EVERYWHERE
    for session in (laptop, phone, renewed):
        assert await error_codes_of(client, session) == ["AUTH_TOKEN_REVOKED"] * 2
    rows = (await db_session.scalars(select(RefreshToken))).all()
    assert len(rows) == 4
    assert all(row.revoked_at is not None for row in rows)
    user = await db_session.get(User, uuid.UUID(laptop["user"]["id"]))
    assert user is not None
    assert user.token_version == 1


async def test_logout_all_leaves_other_users_signed_in(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    await register(client, email="other@quantis.io")
    other = await login(client, email="other@quantis.io")

    assert (await logout_everywhere(client, session)).status_code == 200

    assert await error_codes_of(client, other) == [None, None]


async def test_signing_in_right_after_logout_all_works(client: httpx.AsyncClient) -> None:
    # Within the same second as the revocation: a version has no clock to disagree with.
    await logout_everywhere(client, await registered_login(client))

    again = await login(client)

    assert decode_access_token(again["access_token"]).ver == 1
    assert await error_codes_of(client, again) == [None, None]


async def test_a_demo_user_can_log_out_everywhere(client: httpx.AsyncClient) -> None:
    demo = (await client.post(DEMO_PATH)).json()

    response = await logout_everywhere(client, demo)

    assert response.status_code == 200
    assert await error_codes_of(client, demo) == ["AUTH_TOKEN_REVOKED"] * 2


async def test_logout_all_keeps_the_time_of_earlier_revocations(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    first = await registered_login(client)
    second = await login(client)
    await logout_with(client, first["refresh_token"])
    by_hash = select(RefreshToken).where(RefreshToken.token_hash == digest(first["refresh_token"]))
    before = (await db_session.scalars(by_hash)).one().revoked_at

    assert (await logout_everywhere(client, second)).status_code == 200

    refreshed = by_hash.execution_options(populate_existing=True)
    assert (await db_session.scalars(refreshed)).one().revoked_at == before


async def test_logout_all_needs_a_valid_access_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)
    user_id = uuid.UUID(session["user"]["id"])
    expired = create_access_token(
        user_id=user_id, email=EMAIL, is_demo=False, now=datetime.now(UTC) - timedelta(hours=1)
    )

    missing = await client.post(LOGOUT_ALL_PATH)
    refused = [
        await client.post(LOGOUT_ALL_PATH, headers=bearer(token))
        for token in ("not-a-jwt", session["refresh_token"], expired)
    ]
    await logout_everywhere(client, session)
    revoked = await logout_everywhere(client, session)

    answers = [missing, *refused, revoked]
    assert [answer.status_code for answer in answers] == [401] * 5
    assert [answer.json()["error_code"] for answer in answers] == [
        "AUTH_TOKEN_INVALID",
        "AUTH_TOKEN_INVALID",
        "AUTH_TOKEN_INVALID",
        "AUTH_TOKEN_EXPIRED",
        "AUTH_TOKEN_REVOKED",
    ]
    assert {answer.headers["WWW-Authenticate"] for answer in answers} == {"Bearer"}
    user = await db_session.get(User, user_id)
    assert user is not None
    assert user.token_version == 1  # only the accepted request counted


async def test_logout_all_has_no_rate_limit(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    user_id = uuid.UUID(session["user"]["id"])

    statuses = [
        (
            await client.post(
                LOGOUT_ALL_PATH,
                headers=bearer(
                    create_access_token(
                        user_id=user_id, email=EMAIL, is_demo=False, token_version=version
                    )
                ),
            )
        ).status_code
        for version in range(70)  # more than any budget on /auth
    ]

    assert statuses == [200] * 70


# --- feature 008: POST /api/v1/auth/change-password (T010) --------------------------------------

CHANGE_PASSWORD_PATH = "/api/v1/auth/change-password"
NEW_PASSWORD = "R0tatedPassword"
WRONG_CURRENT_PASSWORD = {
    "detail": "Current password is incorrect.",
    "error_code": "AUTH_INVALID_CREDENTIALS",
}


async def change_password(
    client: httpx.AsyncClient,
    session: dict[str, Any],
    *,
    current: str = PASSWORD,
    new: str = NEW_PASSWORD,
    **headers: str,
) -> httpx.Response:
    return await client.post(
        CHANGE_PASSWORD_PATH,
        json={"current_password": current, "new_password": new},
        headers={**bearer(session["access_token"]), **headers},
    )


async def test_changing_the_password_replaces_it(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await registered_login(client)

    response = await change_password(client, session)

    assert response.status_code == 200
    assert "hashed_password" not in response.text
    assert (await attempt_login(client)).json() == INVALID_CREDENTIALS
    assert (await attempt_login(client, password=NEW_PASSWORD)).status_code == 200
    user = await db_session.get(User, uuid.UUID(session["user"]["id"]))
    assert user is not None
    assert user.hashed_password.startswith("$argon2id$")
    assert verify_password(NEW_PASSWORD, user.hashed_password)
    assert user.token_version == 1


async def test_changing_the_password_keeps_this_device_and_signs_out_the_others(
    client: httpx.AsyncClient,
) -> None:
    laptop = await registered_login(client)
    phone = await login(client)

    fresh = (await change_password(client, laptop)).json()

    assert set(fresh) == {"access_token", "refresh_token", "token_type", "expires_in", "user"}
    assert fresh["expires_in"] == 900
    assert decode_access_token(fresh["access_token"]).ver == 1
    for session in (laptop, phone):
        assert await error_codes_of(client, session) == ["AUTH_TOKEN_REVOKED"] * 2
    # The spent tokens above belong to other families, so replaying them left this one alone.
    assert await error_codes_of(client, fresh) == [None, None]


async def test_the_new_session_is_another_family_with_thirty_days_of_its_own(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    old = await registered_login(client)
    aged = (await db_session.scalars(select(RefreshToken))).one()
    aged.session_expires_at = datetime.now(UTC) + timedelta(days=1)
    await db_session.commit()

    fresh = (await change_password(client, old)).json()

    rows = {row.token_hash: row for row in (await db_session.scalars(select(RefreshToken))).all()}
    new = rows[digest(fresh["refresh_token"])]
    assert new.family_id not in {None, aged.family_id}
    assert new.session_expires_at is not None
    assert new.session_expires_at > datetime.now(UTC) + timedelta(days=29)


async def test_the_profile_in_the_answer_is_the_stored_one(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)

    fresh = (await change_password(client, session)).json()

    profile = await client.get(ME_PATH, headers=bearer(fresh["access_token"]))
    assert profile.json() == fresh["user"]
    assert fresh["user"]["updated_at"] > session["user"]["updated_at"]


async def test_changing_the_password_leaves_other_users_alone(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    await register(client, email="other@quantis.io")
    other = await login(client, email="other@quantis.io")

    assert (await change_password(client, session)).status_code == 200

    assert await error_codes_of(client, other) == [None, None]
    assert (await attempt_login(client, email="other@quantis.io")).status_code == 200


async def test_a_wrong_current_password_is_a_403_that_changes_nothing(
    client: httpx.AsyncClient,
) -> None:
    session = await registered_login(client)

    # The same new password as well: whether it repeats the current one is not for a guesser.
    responses = [
        await change_password(client, session, current=WRONG_PASSWORD),
        await change_password(client, session, current=WRONG_PASSWORD, new=WRONG_PASSWORD),
    ]

    for response in responses:
        # Not a 401, which would make the page renew its session and try again.
        assert response.status_code == 403
        assert response.json() == WRONG_CURRENT_PASSWORD
        assert "WWW-Authenticate" not in response.headers
    assert (await attempt_login(client)).status_code == 200
    assert await error_codes_of(client, session) == [None, None]


async def test_the_new_password_must_differ_from_the_current_one(
    client: httpx.AsyncClient,
) -> None:
    session = await registered_login(client)

    response = await change_password(client, session, new=PASSWORD)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "New password must differ from the current password.",
        "error_code": "VALIDATION_ERROR",
    }
    assert await error_codes_of(client, session) == [None, None]


async def test_a_demo_account_cannot_change_its_password(client: httpx.AsyncClient) -> None:
    demo = (await client.post(DEMO_PATH)).json()

    response = await change_password(client, demo)

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Demo accounts cannot change passwords.",
        "error_code": "AUTH_DEMO_FORBIDDEN",
    }
    assert await error_codes_of(client, demo) == [None, None]


NEW_PASSWORD_RULE = "body.new_password: Must contain at least one letter and one number."


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        pytest.param(
            {"current_password": PASSWORD, "new_password": "onlyletters"},
            NEW_PASSWORD_RULE,
            id="no-digit",
        ),
        pytest.param(
            {"current_password": PASSWORD, "new_password": "1234567890"},
            NEW_PASSWORD_RULE,
            id="no-letter",
        ),
        pytest.param(
            {"current_password": PASSWORD, "new_password": "Ab1"},
            "body.new_password: String should have at least 8 characters",
            id="short",
        ),
        pytest.param(
            {"current_password": PASSWORD, "new_password": "Ab1" * 43},
            "body.new_password: String should have at most 128 characters",
            id="long",
        ),
        pytest.param(
            {"current_password": "", "new_password": NEW_PASSWORD},
            "body.current_password: String should have at least 1 character",
            id="empty-current",
        ),
        pytest.param(
            {"current_password": PASSWORD}, "body.new_password: Field required", id="missing"
        ),
        pytest.param(
            {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "email": EMAIL},
            "body.email: Extra inputs are not permitted",
            id="extra",
        ),
    ],
)
async def test_an_invalid_password_change_is_a_422_in_plain_words(
    payload: dict[str, str], detail: str, client: httpx.AsyncClient
) -> None:
    session = await registered_login(client)

    response = await client.post(
        CHANGE_PASSWORD_PATH, json=payload, headers=bearer(session["access_token"])
    )

    assert response.status_code == 422
    assert response.json() == {"detail": detail, "error_code": "VALIDATION_ERROR"}
    assert (await attempt_login(client)).status_code == 200


async def test_changing_the_password_needs_a_valid_access_token(client: httpx.AsyncClient) -> None:
    session = await registered_login(client)
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}

    missing = await client.post(CHANGE_PASSWORD_PATH, json=body)
    malformed = await client.post(CHANGE_PASSWORD_PATH, json=body, headers=bearer("not-a-jwt"))
    await logout_everywhere(client, session)
    revoked = await change_password(client, session)

    answers = [missing, malformed, revoked]
    assert [answer.status_code for answer in answers] == [401] * 3
    assert [answer.json()["error_code"] for answer in answers] == [
        "AUTH_TOKEN_INVALID",
        "AUTH_TOKEN_INVALID",
        "AUTH_TOKEN_REVOKED",
    ]
    assert (await attempt_login(client)).status_code == 200


@pytest.mark.parametrize(
    ("same_network", "other_network"),
    [
        pytest.param(["198.51.100.1"] * 6, "198.51.100.2", id="ipv4"),
        pytest.param(
            [f"2001:db8:abcd:12::{n}" for n in range(1, 7)], "2001:db8:abcd:13::1", id="ipv6-64"
        ),
    ],
)
async def test_a_network_gets_five_password_changes_an_hour(
    same_network: list[str],
    other_network: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure(monkeypatch, ENV="staging")

    async with client_for(db_session) as client:
        session = await registered_login(client)
        spent = [
            await change_password(
                client, session, current=WRONG_PASSWORD, **{"X-Forwarded-For": ip}
            )
            for ip in same_network
        ]
        elsewhere = await change_password(client, session, **{"X-Forwarded-For": other_network})

    assert [response.status_code for response in spent] == [403] * 5 + [429]
    assert spent[-1].json() == {
        "detail": "Too many password change attempts. Try again later.",
        "error_code": "AUTH_RATE_LIMITED",
    }
    assert 3590 <= int(spent[-1].headers["Retry-After"]) <= 3600
    assert elsewhere.status_code == 200


async def test_requests_without_a_valid_token_do_not_spend_the_password_budget(
    client: httpx.AsyncClient,
) -> None:
    # The page renews an expired token and repeats the request, and nobody who shares the
    # network may keep the owner of an account from changing the password.
    session = await registered_login(client)

    strangers = [await change_password(client, {"access_token": "not-a-jwt"}) for _ in range(6)]

    assert [response.status_code for response in strangers] == [401] * 6
    assert (await change_password(client, session)).status_code == 200


async def test_a_password_change_waits_for_a_password_slot_like_a_sign_in(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, PASSWORD_OP_TIMEOUT_SECONDS="0.1")

    async with client_for(db_session) as client:
        session = await registered_login(client)
        async with saturated_password_pool(monkeypatch):
            response = await change_password(client, session)

        assert response.status_code == 429
        assert response.headers["Retry-After"] == "5"
        assert response.json() == {
            "detail": "The server is busy. Try again later.",
            "error_code": "AUTH_RATE_LIMITED",
        }
        assert await error_codes_of(client, session) == [None, None]


async def test_changing_the_password_reopens_an_account_closed_by_failed_sign_ins(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, ENV="staging", LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW="1")

    async with client_for(db_session) as client:
        session = await registered_login(client)
        await attempt_login(client, password=WRONG_PASSWORD)
        closed = await attempt_login(client)
        await change_password(client, session, current=WRONG_PASSWORD)
        still_closed = await attempt_login(client)
        await change_password(client, session)
        reopened = await attempt_login(client, password=NEW_PASSWORD)

    assert [r.status_code for r in (closed, still_closed, reopened)] == [429, 429, 200]


# --- feature 007: security events ---------------------------------------------------------------

CLIENT_IP = "198.51.100.77"


def client_fields(ip: str = CLIENT_IP) -> dict[str, str]:
    digest_of_ip = hash_client_ip(ip, secret=get_settings().JWT_SECRET_KEY)
    return {"logger": "app.security", "ip_hash": digest_of_ip[:16]}


def account_hash(email: str = EMAIL) -> str:
    return hash_account_key(email, secret=get_settings().JWT_SECRET_KEY)[:16]


def info(name: str, **fields: Any) -> dict[str, Any]:
    return {"severity": "INFO", "event": name, **client_fields(), **fields}


def warning(name: str, **fields: Any) -> dict[str, Any]:
    return {"severity": "WARNING", "event": name, **client_fields(), **fields}


@pytest.fixture
async def visitor(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    """One client with a known public address, as Cloud Run reports it."""
    configure(monkeypatch, ENV="staging")
    async with client_for(db_session) as client:
        client.headers["X-Forwarded-For"] = CLIENT_IP
        yield client


@pytest.fixture
def security_log() -> Iterator[SecurityLog]:
    with SecurityLog.capture() as log:
        yield log


async def test_registrations_are_logged(
    visitor: httpx.AsyncClient, security_log: SecurityLog
) -> None:
    created = await register(visitor)
    duplicate = await register(visitor, "  ANALYST@quantis.io ")

    assert (created.status_code, duplicate.status_code) == (201, 409)
    assert security_log.events == [
        info("auth.register.succeeded", user_id=created.json()["id"]),
        warning("auth.register.failed", reason="email_already_exists", account_hash=account_hash()),
    ]


async def test_sign_ins_are_logged(visitor: httpx.AsyncClient, security_log: SecurityLog) -> None:
    user_id = (await register(visitor)).json()["id"]
    security_log.records.clear()

    await attempt_login(visitor)
    await attempt_login(visitor, password=WRONG_PASSWORD)
    await attempt_login(visitor, email="ghost@quantis.io")

    # The event for an address nobody registered looks the same, but for its hash.
    failed = {"reason": "invalid_credentials"}
    assert security_log.events == [
        info("auth.login.succeeded", user_id=user_id),
        warning("auth.login.failed", **failed, account_hash=account_hash()),
        warning("auth.login.failed", **failed, account_hash=account_hash("ghost@quantis.io")),
    ]


async def test_demo_sessions_are_logged(
    visitor: httpx.AsyncClient, security_log: SecurityLog
) -> None:
    demo = (await visitor.post(DEMO_PATH)).json()

    assert security_log.events == [info("auth.demo.succeeded", user_id=demo["user"]["id"])]


async def test_renewals_and_replays_are_logged_with_the_account_they_belong_to(
    visitor: httpx.AsyncClient, security_log: SecurityLog
) -> None:
    session = await registered_login(visitor)
    user_id = session["user"]["id"]
    security_log.records.clear()

    for _ in range(3):
        await refresh_with(visitor, session["refresh_token"])
    await refresh_with(visitor, "u" * 64)

    assert security_log.events == [
        info("auth.refresh.succeeded", user_id=user_id),
        # The first replay ends a live session; the second finds nothing left to revoke.
        warning("auth.refresh.family_revoked", user_id=user_id),
        warning("auth.refresh.failed", reason="token_revoked", user_id=user_id),
        warning("auth.refresh.failed", reason="token_revoked", user_id=user_id),
        warning("auth.refresh.failed", reason="token_invalid"),
    ]


async def test_a_renewal_with_an_expired_token_is_logged(
    visitor: httpx.AsyncClient, db_session: AsyncSession, security_log: SecurityLog
) -> None:
    session = await registered_login(visitor)
    row = (await db_session.scalars(select(RefreshToken))).one()
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    security_log.records.clear()

    await refresh_with(visitor, session["refresh_token"])

    assert security_log.events == [
        warning("auth.refresh.failed", reason="token_expired", user_id=session["user"]["id"])
    ]


async def test_a_renewal_after_the_demo_hour_is_logged(
    visitor: httpx.AsyncClient, db_session: AsyncSession, security_log: SecurityLog
) -> None:
    demo = (await visitor.post(DEMO_PATH)).json()
    await backdate_user(db_session, demo["user"]["id"], timedelta(hours=1, seconds=1))
    security_log.records.clear()

    refused = await refresh_with(visitor, demo["refresh_token"])

    assert security_log.events == [
        warning("auth.refresh.failed", reason="demo_session_expired", user_id=demo["user"]["id"])
    ]
    # The account is for the log only.
    assert set(refused.json()) == {"detail", "error_code"}


async def test_sign_outs_are_logged(visitor: httpx.AsyncClient, security_log: SecurityLog) -> None:
    session = await registered_login(visitor)
    security_log.records.clear()

    await logout_with(visitor, session["refresh_token"])
    await logout_with(visitor, "u" * 64)

    assert security_log.events == [
        info("auth.logout.succeeded", user_id=session["user"]["id"]),
        warning("auth.logout.failed", reason="token_invalid"),
    ]


async def test_signing_out_everywhere_is_logged(
    visitor: httpx.AsyncClient, security_log: SecurityLog
) -> None:
    session = await registered_login(visitor)
    security_log.records.clear()

    await logout_everywhere(visitor, session)
    await logout_everywhere(visitor, session)  # refused: the token is revoked

    assert security_log.events == [info("auth.logout_all.succeeded", user_id=session["user"]["id"])]


async def test_password_changes_are_logged(
    visitor: httpx.AsyncClient, security_log: SecurityLog
) -> None:
    session = await registered_login(visitor)
    demo = (await visitor.post(DEMO_PATH)).json()
    user_id, demo_id = session["user"]["id"], demo["user"]["id"]
    security_log.records.clear()

    await change_password(visitor, demo)
    await change_password(visitor, session, current=WRONG_PASSWORD)
    await change_password(visitor, session, new=PASSWORD)  # refused by a rule, not a guess
    await change_password(visitor, session)

    failed = "auth.password_change.failed"
    assert security_log.events == [
        warning(failed, reason="demo_account", user_id=demo_id),
        warning(failed, reason="invalid_credentials", user_id=user_id),
        info("auth.password_change.succeeded", user_id=user_id),
    ]


async def test_a_refused_burst_of_password_changes_is_logged(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, security_log: SecurityLog
) -> None:
    configure(monkeypatch, ENV="staging", PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR="1")

    async with client_for(db_session) as client:
        client.headers["X-Forwarded-For"] = CLIENT_IP
        session = await registered_login(client)
        await change_password(client, session, current=WRONG_PASSWORD)
        security_log.records.clear()
        refused = await change_password(client, session)

    assert security_log.events == [
        warning(
            "rate_limit.rejected",
            scope="ip",
            limiter="password_change",
            error_code="AUTH_RATE_LIMITED",
            retry_after=int(refused.headers["Retry-After"]),
        )
    ]


async def test_refusals_say_whether_the_network_or_the_account_was_spent(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, security_log: SecurityLog
) -> None:
    configure(
        monkeypatch,
        ENV="staging",
        LOGIN_RATE_LIMIT_PER_MINUTE="2",
        LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW="1",
    )

    async with client_for(db_session) as client:
        client.headers["X-Forwarded-For"] = CLIENT_IP
        responses = [await attempt_login(client) for _ in range(3)]

    assert [r.status_code for r in responses] == [401, 429, 429]
    assert security_log.events[1:] == [
        warning(
            "rate_limit.rejected",
            scope="account",
            limiter="login_account",
            error_code="AUTH_RATE_LIMITED",
            retry_after=int(responses[1].headers["Retry-After"]),
            account_hash=account_hash(),
        ),
        warning(
            "rate_limit.rejected",
            scope="ip",
            limiter="login",
            error_code="AUTH_RATE_LIMITED",
            retry_after=int(responses[2].headers["Retry-After"]),
        ),
    ]


async def test_no_event_holds_an_address_a_password_or_a_token(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, security_log: SecurityLog
) -> None:
    configure(
        monkeypatch,
        ENV="staging",
        LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW="1",
        REGISTER_RATE_LIMIT_PER_HOUR="2",
    )
    private = [EMAIL, "quantis.io", CLIENT_IP, "demo.quantis.local"]
    private += [PASSWORD, WRONG_PASSWORD, NEW_PASSWORD]

    async with client_for(db_session) as client:
        client.headers["X-Forwarded-For"] = CLIENT_IP
        for _ in range(3):
            await register(client)
        demo = (await client.post(DEMO_PATH)).json()
        session = await login(client)
        renewed = (await refresh_with(client, session["refresh_token"])).json()
        for token in (session["refresh_token"], "u" * 64):
            await refresh_with(client, token)
        await logout_with(client, renewed["refresh_token"])
        await logout_with(client, "u" * 64)
        await change_password(client, session, current=WRONG_PASSWORD)
        changed = (await change_password(client, session)).json()
        await logout_everywhere(client, changed)
        for _ in range(2):
            await attempt_login(client, password=WRONG_PASSWORD)
        for tokens in (demo, session, renewed, changed):
            private += [tokens["access_token"], tokens["refresh_token"]]
            private.append(digest(tokens["refresh_token"]))

    assert {event["event"] for event in security_log.events} == {
        "auth.register.succeeded",
        "auth.register.failed",
        "auth.demo.succeeded",
        "auth.login.succeeded",
        "auth.login.failed",
        "auth.refresh.succeeded",
        "auth.refresh.failed",
        "auth.refresh.family_revoked",
        "auth.logout.succeeded",
        "auth.logout.failed",
        "auth.logout_all.succeeded",
        "auth.password_change.succeeded",
        "auth.password_change.failed",
        "rate_limit.rejected",
    }
    written = "\n".join(security_log.lines).lower()
    assert [value for value in private if value.lower() in written] == []
