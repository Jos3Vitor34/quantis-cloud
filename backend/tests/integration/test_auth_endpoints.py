"""Integration tests for the demo session endpoints (`POST /auth/demo`, `GET /auth/me`)."""

import hashlib
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.security import create_access_token, decode_access_token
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
