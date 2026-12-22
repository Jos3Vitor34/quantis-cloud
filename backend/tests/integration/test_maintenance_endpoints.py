"""T005: `POST /api/v1/internal/maintenance/sweep` (`runMaintenanceSweep`) against Postgres."""

import hashlib
import logging
import os
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from google.oauth2 import id_token
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    Anomaly,
    AuditJob,
    FlaggedTransactionAnomaly,
    RefreshToken,
    TransactionBatchEvaluation,
    User,
)
from app.services.storage_service import batch_key, upload_key

SWEEP_PATH = "/api/v1/internal/maintenance/sweep"
OIDC_AUDIENCE = "https://quantis-api-test-uc.a.run.app"
SCHEDULER_SERVICE_ACCOUNT = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
VALID_OIDC_TOKEN = "valid.cloud-scheduler.oidc-token"
OTHER_ACCOUNT_TOKEN = "valid.other-service-account.oidc-token"
VALID = {"Authorization": f"Bearer {VALID_OIDC_TOKEN}"}
AUDIT_RECOVERY_MESSAGE = "Audit job timed out and was marked failed by system recovery."
BATCH_RECOVERY_MESSAGE = "Batch evaluation timed out and was marked failed by system recovery."
COUNTERS = (
    "recovered_audit_jobs",
    "recovered_batch_evaluations",
    "deleted_demo_users",
    "deleted_audit_jobs",
    "deleted_batch_evaluations",
    "deleted_refresh_tokens",
    "deleted_local_files",
)
NOTHING_SWEPT = dict.fromkeys(COUNTERS, 0)


def ago(**delta: float) -> datetime:
    return datetime.now(UTC) - timedelta(**delta)


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    directory.mkdir()
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


@pytest.fixture(autouse=True)
def cloud_scheduler_oidc(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Google's ID token check, without the network: returns the tokens it was shown."""
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", OIDC_AUDIENCE)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", SCHEDULER_SERVICE_ACCOUNT)
    get_settings.cache_clear()
    seen: list[str] = []

    def verify(token: str, request: object, audience: str | None = None) -> dict[str, Any]:
        seen.append(token)
        emails = {
            VALID_OIDC_TOKEN: SCHEDULER_SERVICE_ACCOUNT,
            OTHER_ACCOUNT_TOKEN: "intruder@another-project.iam.gserviceaccount.com",
        }
        if token not in emails or audience != OIDC_AUDIENCE:
            raise ValueError("Could not verify token signature.")
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "email": emails[token],
            "email_verified": True,
        }

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    return seen


# --- Row and file builders ----------------------------------------------------------------------


async def add_user(session: AsyncSession, *, is_demo: bool, created_at: datetime) -> User:
    user = User(
        email=f"{'demo-' if is_demo else ''}{uuid.uuid4()}@example.com",
        hashed_password="$argon2id$locked",
        is_demo=is_demo,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(user)
    await session.flush()
    return user


async def add_job(
    session: AsyncSession,
    *,
    user: User | None,
    status: str,
    updated_at: datetime,
    upload_dir: Path | None = None,
    completed_at: datetime | None = None,
    error_message: str | None = None,
) -> AuditJob:
    job = AuditJob(
        user_id=None if user is None else user.id,
        is_sample=user is None,
        filename="ledger.csv",
        file_format="CSV",
        file_size_bytes=64,
        status=status,
        created_at=updated_at,
        updated_at=updated_at,
        completed_at=completed_at,
        error_message=error_message,
    )
    session.add(job)
    await session.flush()
    if upload_dir is not None:
        (upload_dir / upload_key(job.id, "CSV")).write_bytes(b"invoice,amount\nINV-1,10\n")
    return job


async def add_batch(
    session: AsyncSession,
    *,
    user: User | None,
    status: str,
    updated_at: datetime,
    upload_dir: Path | None = None,
    completed_at: datetime | None = None,
) -> TransactionBatchEvaluation:
    # One INSERT: a later UPDATE would run `onupdate` and make the row look fresh.
    batch_id = uuid.uuid4()
    batch = TransactionBatchEvaluation(
        id=batch_id,
        user_id=None if user is None else user.id,
        is_sample=user is None,
        batch_name="Nightly_Wires",
        status=status,
        total_transactions=3,
        storage_key=None if upload_dir is None else batch_key(batch_id),
        created_at=updated_at,
        updated_at=updated_at,
        completed_at=completed_at,
    )
    session.add(batch)
    await session.flush()
    if upload_dir is not None:
        (upload_dir / batch_key(batch_id)).write_bytes(b'{"transactions": []}')
    return batch


async def add_refresh_token(
    session: AsyncSession,
    user: User,
    *,
    expires_at: datetime,
    revoked_at: datetime | None = None,
) -> RefreshToken:
    token = RefreshToken(
        user_id=user.id,
        token_hash=hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
        expires_at=expires_at,
        revoked_at=revoked_at,
    )
    session.add(token)
    await session.flush()
    return token


def age_file(path: Path, *, hours: float) -> Path:
    stamp = ago(hours=hours).timestamp()
    os.utime(path, (stamp, stamp))
    return path


async def reload[T](session: AsyncSession, model: type[T], row_id: uuid.UUID) -> T | None:
    return await session.get(model, row_id, populate_existing=True)


async def count(session: AsyncSession, model: type[Any]) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def sweep(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(SWEEP_PATH, headers=VALID)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def counters(body: dict[str, Any]) -> dict[str, Any]:
    return {name: body[name] for name in COUNTERS}


# --- OIDC guard --------------------------------------------------------------------------------


async def test_a_sweep_without_a_token_is_refused_and_changes_nothing(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    job = await add_job(
        db_session, user=user, status="PENDING", updated_at=ago(hours=2), upload_dir=upload_dir
    )
    demo = await add_user(db_session, is_demo=True, created_at=ago(hours=5))
    await db_session.commit()

    response = await client.post(SWEEP_PATH)

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    reloaded = await reload(db_session, AuditJob, job.id)
    assert reloaded is not None and reloaded.status == "PENDING"
    assert (upload_dir / upload_key(job.id, "CSV")).exists()
    assert await reload(db_session, User, demo.id) is not None


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer forged.oidc.token",
        f"Bearer {OTHER_ACCOUNT_TOKEN}",
        f"Basic {VALID_OIDC_TOKEN}",
    ],
    ids=["forged", "another-service-account", "basic-scheme"],
)
async def test_a_sweep_with_an_unverified_token_is_refused(
    client: httpx.AsyncClient, authorization: str
) -> None:
    response = await client.post(SWEEP_PATH, headers={"Authorization": authorization})

    assert response.status_code == 401
    assert response.json() == {
        "detail": response.json()["detail"],
        "error_code": "AUTH_TOKEN_INVALID",
    }


async def test_a_quantis_access_token_cannot_run_the_sweep(client: httpx.AsyncClient) -> None:
    demo = await client.post("/api/v1/auth/demo")
    access_token = demo.json()["access_token"]

    response = await client.post(SWEEP_PATH, headers={"Authorization": f"Bearer {access_token}"})

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


async def test_a_blank_oidc_configuration_refuses_every_token(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", "")
    get_settings.cache_clear()

    response = await client.post(SWEEP_PATH, headers=VALID)

    assert response.status_code == 401


# --- An empty sweep ----------------------------------------------------------------------------


async def test_a_sweep_with_nothing_to_do_reports_zero_and_its_utc_time(
    client: httpx.AsyncClient,
) -> None:
    before = datetime.now(UTC)

    body = await sweep(client)

    assert counters(body) == NOTHING_SWEPT
    executed_at = datetime.fromisoformat(body["executed_at"])
    assert executed_at.utcoffset() == timedelta(0)
    assert before <= executed_at <= datetime.now(UTC)


async def test_a_sweep_logs_its_counters_at_info(
    client: httpx.AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    await add_job(db_session, user=user, status="PROCESSING", updated_at=ago(hours=1))
    await db_session.commit()
    caplog.set_level(logging.INFO, logger="app.services.maintenance_service")

    body = await sweep(client)

    records = [
        r for r in caplog.records if getattr(r, "event", None) == "maintenance_sweep_completed"
    ]
    assert len(records) == 1
    [record] = records
    assert record.levelno == logging.INFO
    assert {name: getattr(record, name) for name in COUNTERS} == counters(body)
    assert body["recovered_audit_jobs"] == 1
    for name in COUNTERS:
        assert f"{name}={body[name]}" in record.getMessage()


# --- Stranded audit jobs -----------------------------------------------------------------------


async def test_stranded_pending_and_processing_audit_jobs_are_failed_and_their_uploads_deleted(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    pending = await add_job(
        db_session, user=user, status="PENDING", updated_at=ago(minutes=31), upload_dir=upload_dir
    )
    processing = await add_job(
        db_session,
        user=user,
        status="PROCESSING",
        updated_at=ago(hours=6),
        upload_dir=upload_dir,
    )
    await db_session.commit()
    before = datetime.now(UTC)

    body = await sweep(client)

    assert body["recovered_audit_jobs"] == 2
    for job in (pending, processing):
        recovered = await reload(db_session, AuditJob, job.id)
        assert recovered is not None
        assert recovered.status == "FAILED"
        assert recovered.error_message == AUDIT_RECOVERY_MESSAGE
        assert recovered.completed_at is not None
        assert before <= recovered.completed_at <= datetime.now(UTC)
        assert not (upload_dir / upload_key(job.id, "CSV")).exists()


async def test_a_stranded_audit_job_without_an_upload_is_still_recovered(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    job = await add_job(db_session, user=user, status="PROCESSING", updated_at=ago(hours=1))
    await db_session.commit()

    body = await sweep(client)

    assert body["recovered_audit_jobs"] == 1
    recovered = await reload(db_session, AuditJob, job.id)
    assert recovered is not None and recovered.status == "FAILED"


async def test_fresh_and_finished_audit_jobs_are_untouched(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    fresh_pending = await add_job(
        db_session, user=user, status="PENDING", updated_at=ago(minutes=29), upload_dir=upload_dir
    )
    fresh_processing = await add_job(
        db_session, user=user, status="PROCESSING", updated_at=ago(minutes=1)
    )
    finished_at = ago(days=3)
    completed = await add_job(
        db_session,
        user=user,
        status="COMPLETED",
        updated_at=finished_at,
        completed_at=finished_at,
        upload_dir=upload_dir,
    )
    failed = await add_job(
        db_session,
        user=user,
        status="FAILED",
        updated_at=finished_at,
        completed_at=finished_at,
        error_message="The spreadsheet has no data rows.",
    )
    await db_session.commit()

    body = await sweep(client)

    assert body["recovered_audit_jobs"] == 0
    for job, status in (
        (fresh_pending, "PENDING"),
        (fresh_processing, "PROCESSING"),
        (completed, "COMPLETED"),
    ):
        reloaded = await reload(db_session, AuditJob, job.id)
        assert reloaded is not None and reloaded.status == status
    assert (upload_dir / upload_key(fresh_pending.id, "CSV")).exists()
    # A completed job keeps its upload: the feature 003 export reads it again.
    assert (upload_dir / upload_key(completed.id, "CSV")).exists()
    still_failed = await reload(db_session, AuditJob, failed.id)
    assert still_failed is not None
    assert still_failed.error_message == "The spreadsheet has no data rows."
    assert still_failed.completed_at == finished_at


async def test_the_audit_job_timeout_comes_from_settings(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STALE_AUDIT_JOB_TIMEOUT_MINUTES", "120")
    get_settings.cache_clear()
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    job = await add_job(db_session, user=user, status="PENDING", updated_at=ago(minutes=90))
    await db_session.commit()

    body = await sweep(client)

    assert body["recovered_audit_jobs"] == 0
    reloaded = await reload(db_session, AuditJob, job.id)
    assert reloaded is not None and reloaded.status == "PENDING"


# --- Stranded batch evaluations -----------------------------------------------------------------


async def test_stranded_queued_and_running_batches_are_failed_and_their_payloads_deleted(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    queued = await add_batch(
        db_session, user=user, status="QUEUED", updated_at=ago(minutes=16), upload_dir=upload_dir
    )
    running = await add_batch(
        db_session, user=user, status="RUNNING", updated_at=ago(hours=3), upload_dir=upload_dir
    )
    await db_session.commit()
    before = datetime.now(UTC)

    body = await sweep(client)

    assert body["recovered_batch_evaluations"] == 2
    for batch in (queued, running):
        recovered = await reload(db_session, TransactionBatchEvaluation, batch.id)
        assert recovered is not None
        assert recovered.status == "FAILED"
        assert recovered.error_message == BATCH_RECOVERY_MESSAGE
        assert recovered.completed_at is not None
        assert before <= recovered.completed_at <= datetime.now(UTC)
        # As when the worker fails a batch: the payload is gone, and so is its key.
        assert recovered.storage_key is None
        assert not (upload_dir / batch_key(batch.id)).exists()


async def test_fresh_and_finished_batches_are_untouched(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    fresh = await add_batch(
        db_session, user=user, status="QUEUED", updated_at=ago(minutes=14), upload_dir=upload_dir
    )
    finished_at = ago(days=2)
    completed = await add_batch(
        db_session, user=user, status="COMPLETED", updated_at=finished_at, completed_at=finished_at
    )
    await db_session.commit()

    body = await sweep(client)

    assert body["recovered_batch_evaluations"] == 0
    reloaded = await reload(db_session, TransactionBatchEvaluation, fresh.id)
    assert reloaded is not None
    assert reloaded.status == "QUEUED"
    assert reloaded.storage_key == batch_key(fresh.id)
    assert (upload_dir / batch_key(fresh.id)).exists()
    still_completed = await reload(db_session, TransactionBatchEvaluation, completed.id)
    assert still_completed is not None
    assert still_completed.status == "COMPLETED"
    assert still_completed.error_message is None


async def test_the_batch_timeout_comes_from_settings(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STALE_BATCH_EVALUATION_TIMEOUT_MINUTES", "5")
    get_settings.cache_clear()
    user = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    batch = await add_batch(db_session, user=user, status="RUNNING", updated_at=ago(minutes=6))
    await db_session.commit()

    body = await sweep(client)

    assert body["recovered_batch_evaluations"] == 1
    reloaded = await reload(db_session, TransactionBatchEvaluation, batch.id)
    assert reloaded is not None and reloaded.status == "FAILED"


# --- Expired demo users ------------------------------------------------------------------------


async def test_expired_demo_users_are_deleted_with_every_row_they_own(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    expired = await add_user(db_session, is_demo=True, created_at=ago(hours=2, minutes=1))
    token = await add_refresh_token(db_session, expired, expires_at=ago(hours=1))
    job = await add_job(
        db_session,
        user=expired,
        status="COMPLETED",
        updated_at=ago(hours=2),
        completed_at=ago(hours=2),
    )
    anomaly = Anomaly(
        audit_job_id=job.id,
        anomaly_type="MISSING_VALUE",
        severity="LOW",
        row_index=3,
        column_name="amount",
        observed_value="",
        expected_or_threshold="A value",
        details={},
    )
    db_session.add(anomaly)
    batch = await add_batch(
        db_session,
        user=expired,
        status="COMPLETED",
        updated_at=ago(hours=2),
        completed_at=ago(hours=2),
    )
    flagged = FlaggedTransactionAnomaly(
        batch_evaluation_id=batch.id,
        transaction_id="TXN-001",
        row_index=1,
        amount=5000.0,
        counterparty="Acme Corp",
        transaction_timestamp="2026-12-07T09:00:00Z",
        anomaly_category="ROUND_NUMBER_SPIKE",
        severity="MEDIUM",
        confidence_score=0.7,
        audit_flags=["ROUND_NUMBER_SPIKE"],
        explanation="A round amount well above the batch median.",
    )
    db_session.add(flagged)
    await db_session.commit()

    body = await sweep(client)

    assert body["deleted_demo_users"] == 1
    # Cascaded rows are neither tokens pruned for age nor standard accounts' rows.
    assert body["deleted_refresh_tokens"] == 0
    assert body["deleted_audit_jobs"] == 0
    assert body["deleted_batch_evaluations"] == 0
    assert await reload(db_session, User, expired.id) is None
    assert await reload(db_session, RefreshToken, token.id) is None
    assert await reload(db_session, AuditJob, job.id) is None
    assert await reload(db_session, Anomaly, anomaly.id) is None
    assert await reload(db_session, TransactionBatchEvaluation, batch.id) is None
    assert await reload(db_session, FlaggedTransactionAnomaly, flagged.id) is None


async def test_active_demo_users_standard_users_and_shared_samples_are_kept(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    active_demo = await add_user(db_session, is_demo=True, created_at=ago(hours=1, minutes=59))
    standard = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    sample_job = await add_job(
        db_session,
        user=None,
        status="COMPLETED",
        updated_at=ago(days=60),
        completed_at=ago(days=60),
    )
    sample_batch = await add_batch(
        db_session,
        user=None,
        status="COMPLETED",
        updated_at=ago(days=60),
        completed_at=ago(days=60),
    )
    await db_session.commit()

    body = await sweep(client)

    assert body["deleted_demo_users"] == 0
    assert await reload(db_session, User, active_demo.id) is not None
    assert await reload(db_session, User, standard.id) is not None
    assert await reload(db_session, AuditJob, sample_job.id) is not None
    assert await reload(db_session, TransactionBatchEvaluation, sample_batch.id) is not None


async def test_the_demo_retention_comes_from_settings(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_USER_RETENTION_HOURS", "6")
    get_settings.cache_clear()
    demo = await add_user(db_session, is_demo=True, created_at=ago(hours=5))
    await db_session.commit()

    body = await sweep(client)

    assert body["deleted_demo_users"] == 0
    assert await reload(db_session, User, demo.id) is not None


# --- Standard accounts: age, then a cap per account, then a cap for all of them ----------------


@dataclass(frozen=True)
class Kind:
    """The same three rules hold for audits and for batches, each with its own settings."""

    model: type[AuditJob] | type[TransactionBatchEvaluation]
    counter: str
    per_account: str
    total: str
    in_flight: tuple[str, str]

    async def add(
        self,
        session: AsyncSession,
        user: User | None,
        *,
        created_at: datetime,
        status: str = "COMPLETED",
    ) -> uuid.UUID:
        """A row created at `created_at` and touched just now, so that nothing recovers it."""
        row_id = uuid.uuid4()
        common: dict[str, Any] = {
            "id": row_id,
            "user_id": None if user is None else user.id,
            "is_sample": user is None,
            "status": status,
            "created_at": created_at,
            "updated_at": ago(),
        }
        if self.model is AuditJob:
            session.add(
                AuditJob(**common, filename="ledger.csv", file_format="CSV", file_size_bytes=64)
            )
        else:
            session.add(
                TransactionBatchEvaluation(**common, batch_name="Wires", total_transactions=3)
            )
        await session.flush()
        return row_id

    async def kept(self, session: AsyncSession) -> set[uuid.UUID]:
        return set(await session.scalars(select(self.model.id)))


AUDITS = Kind(
    AuditJob,
    "deleted_audit_jobs",
    "MAX_AUDIT_JOBS_PER_USER",
    "MAX_STANDARD_AUDIT_JOBS_TOTAL",
    ("PENDING", "PROCESSING"),
)
BATCHES = Kind(
    TransactionBatchEvaluation,
    "deleted_batch_evaluations",
    "MAX_BATCH_EVALUATIONS_PER_USER",
    "MAX_STANDARD_BATCH_EVALUATIONS_TOTAL",
    ("QUEUED", "RUNNING"),
)
each_kind = pytest.mark.parametrize("kind", [AUDITS, BATCHES], ids=["audits", "batches"])


def limit(monkeypatch: pytest.MonkeyPatch, **settings: int) -> None:
    for name, value in settings.items():
        monkeypatch.setenv(name, str(value))
    get_settings.cache_clear()


def pruned(body: dict[str, Any]) -> dict[str, Any]:
    return {kind.counter: body[kind.counter] for kind in (AUDITS, BATCHES)}


def only(kind: Kind, deleted: int) -> dict[str, int]:
    return {AUDITS.counter: 0, BATCHES.counter: 0, kind.counter: deleted}


@each_kind
async def test_finished_work_of_a_standard_account_is_deleted_after_30_days(
    client: httpx.AsyncClient, db_session: AsyncSession, kind: Kind
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    for status in ("COMPLETED", "FAILED"):
        await kind.add(db_session, user, created_at=ago(days=30, minutes=1), status=status)
    recent = await kind.add(db_session, user, created_at=ago(days=29, hours=23))
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 2)
    assert await kind.kept(db_session) == {recent}
    assert await reload(db_session, User, user.id) is not None


async def test_the_findings_go_with_the_audit_or_batch_they_belong_to(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    job_id = await AUDITS.add(db_session, user, created_at=ago(days=31))
    batch_id = await BATCHES.add(db_session, user, created_at=ago(days=31))
    db_session.add(
        Anomaly(
            audit_job_id=job_id,
            anomaly_type="MISSING_VALUE",
            severity="LOW",
            observed_value="",
            expected_or_threshold="A value",
        )
    )
    db_session.add(
        FlaggedTransactionAnomaly(
            batch_evaluation_id=batch_id,
            transaction_id="TXN-001",
            row_index=1,
            amount=5000.0,
            counterparty="Acme Corp",
            transaction_timestamp="2026-11-07T09:00:00Z",
            anomaly_category="ROUND_NUMBER_SPIKE",
            severity="MEDIUM",
            confidence_score=0.7,
            explanation="A round amount well above the batch median.",
        )
    )
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == {AUDITS.counter: 1, BATCHES.counter: 1}
    assert await count(db_session, Anomaly) == 0
    assert await count(db_session, FlaggedTransactionAnomaly) == 0


@each_kind
async def test_the_standard_retention_comes_from_settings(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    limit(monkeypatch, STANDARD_DATA_RETENTION_DAYS=7)
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    await kind.add(db_session, user, created_at=ago(days=8))
    recent = await kind.add(db_session, user, created_at=ago(days=6))
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 1)
    assert await kind.kept(db_session) == {recent}


@each_kind
async def test_each_standard_account_keeps_only_its_newest_work(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    limit(monkeypatch, **{kind.per_account: 2})
    busy = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    quiet = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    busy_rows = [await kind.add(db_session, busy, created_at=ago(hours=h)) for h in (1, 2, 3, 4)]
    quiet_rows = [await kind.add(db_session, quiet, created_at=ago(days=d)) for d in (8, 9)]
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 2)
    assert await kind.kept(db_session) == {*busy_rows[:2], *quiet_rows}


@each_kind
async def test_rows_created_at_the_same_instant_are_kept_by_id(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    limit(monkeypatch, **{kind.per_account: 1})
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    same_instant = ago(hours=1)
    rows = [await kind.add(db_session, user, created_at=same_instant) for _ in range(4)]
    await db_session.commit()

    await sweep(client)

    assert await kind.kept(db_session) == {max(rows)}


@each_kind
async def test_all_standard_accounts_together_keep_only_the_newest_work(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    limit(monkeypatch, **{kind.total: 3})
    first = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    second = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    newest = await kind.add(db_session, first, created_at=ago(hours=1))
    second_newest = await kind.add(db_session, second, created_at=ago(hours=2))
    third_newest = await kind.add(db_session, first, created_at=ago(hours=3))
    await kind.add(db_session, second, created_at=ago(hours=4))
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 1)
    assert await kind.kept(db_session) == {newest, second_newest, third_newest}


@each_kind
async def test_what_an_earlier_rule_deletes_takes_no_place_in_a_later_one(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    # Judged all at once, the flood's four rows would push the other account's one out of the
    # total, although two of them go anyway.
    limit(monkeypatch, **{kind.per_account: 2, kind.total: 3})
    flood = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    other = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    flood_rows = [await kind.add(db_session, flood, created_at=ago(hours=h)) for h in (1, 2, 3, 4)]
    other_row = await kind.add(db_session, other, created_at=ago(days=5))
    await kind.add(db_session, other, created_at=ago(days=31))
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 3)
    assert await kind.kept(db_session) == {*flood_rows[:2], other_row}


@each_kind
async def test_work_in_flight_is_neither_deleted_nor_counted(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    limit(monkeypatch, **{kind.per_account: 1, kind.total: 1})
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    waiting, running = kind.in_flight
    rows = {
        await kind.add(db_session, user, created_at=ago(minutes=1), status=waiting),
        await kind.add(db_session, user, created_at=ago(days=31), status=running),
        await kind.add(db_session, user, created_at=ago(hours=1)),
    }
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 0)
    assert await kind.kept(db_session) == rows


@each_kind
async def test_samples_and_active_demo_users_are_outside_the_standard_bounds(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    kind: Kind,
) -> None:
    limit(monkeypatch, **{kind.per_account: 1, kind.total: 1})
    demo = await add_user(db_session, is_demo=True, created_at=ago(hours=1))
    standard = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    rows = {
        await kind.add(db_session, demo, created_at=ago(minutes=1)),
        await kind.add(db_session, demo, created_at=ago(days=31)),
        await kind.add(db_session, None, created_at=ago(minutes=1)),
        await kind.add(db_session, None, created_at=ago(days=400)),
        await kind.add(db_session, standard, created_at=ago(hours=5)),
    }
    await db_session.commit()

    body = await sweep(client)

    assert pruned(body) == only(kind, 0)
    assert await kind.kept(db_session) == rows


# --- Stale refresh tokens ----------------------------------------------------------------------


async def test_refresh_tokens_expired_or_revoked_past_retention_are_deleted(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    long_expired = await add_refresh_token(db_session, user, expires_at=ago(days=7, minutes=1))
    long_revoked = await add_refresh_token(
        db_session, user, expires_at=ago(days=-30), revoked_at=ago(days=8)
    )
    recently_expired = await add_refresh_token(db_session, user, expires_at=ago(days=6))
    recently_revoked = await add_refresh_token(
        db_session, user, expires_at=ago(days=-1), revoked_at=ago(days=6, hours=23)
    )
    active = await add_refresh_token(db_session, user, expires_at=ago(days=-7))
    await db_session.commit()

    body = await sweep(client)

    assert body["deleted_refresh_tokens"] == 2
    assert await reload(db_session, RefreshToken, long_expired.id) is None
    assert await reload(db_session, RefreshToken, long_revoked.id) is None
    for kept in (recently_expired, recently_revoked, active):
        assert await reload(db_session, RefreshToken, kept.id) is not None
    assert await reload(db_session, User, user.id) is not None


async def test_the_refresh_token_retention_comes_from_settings(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REFRESH_TOKEN_RETENTION_DAYS", "1")
    get_settings.cache_clear()
    user = await add_user(db_session, is_demo=False, created_at=ago(days=400))
    token = await add_refresh_token(db_session, user, expires_at=ago(days=2))
    await db_session.commit()

    body = await sweep(client)

    assert body["deleted_refresh_tokens"] == 1
    assert await reload(db_session, RefreshToken, token.id) is None


# --- Local storage ----------------------------------------------------------------------------


async def test_the_local_storage_sweep_runs_with_env_local(
    client: httpx.AsyncClient, upload_dir: Path
) -> None:
    stale_part = upload_dir / ".abc123.part"
    stale_part.write_bytes(b"partial")
    age_file(stale_part, hours=2)
    stale_export = upload_dir / f"{uuid.uuid4()}.export.xlsx"
    stale_export.write_bytes(b"PK")
    age_file(stale_export, hours=25)
    fresh_upload = upload_dir / upload_key(uuid.uuid4(), "XLSX")
    fresh_upload.write_bytes(b"PK")

    body = await sweep(client)

    assert body["deleted_local_files"] == 2
    assert not stale_part.exists()
    assert not stale_export.exists()
    assert fresh_upload.exists()


async def test_the_local_retention_comes_from_settings(
    client: httpx.AsyncClient, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCAL_STORAGE_RETENTION_HOURS", "48")
    get_settings.cache_clear()
    artifact = upload_dir / batch_key(uuid.uuid4())
    artifact.write_bytes(b"{}")
    age_file(artifact, hours=30)

    body = await sweep(client)

    assert body["deleted_local_files"] == 0
    assert artifact.exists()


# --- Idempotency -------------------------------------------------------------------------------


async def test_a_second_sweep_in_a_row_finds_nothing_and_changes_nothing(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for kind in (AUDITS, BATCHES):
        limit(monkeypatch, **{kind.per_account: 1, kind.total: 1})
    standard = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    other = await add_user(db_session, is_demo=False, created_at=ago(days=30))
    for kind in (AUDITS, BATCHES):
        await kind.add(db_session, standard, created_at=ago(days=31))  # past the age
        await kind.add(db_session, standard, created_at=ago(hours=2))  # past the account's cap
        await kind.add(db_session, other, created_at=ago(hours=3))  # past the cap for everybody
    await add_job(
        db_session,
        user=standard,
        status="PROCESSING",
        updated_at=ago(hours=1),
        upload_dir=upload_dir,
    )
    await add_batch(
        db_session, user=standard, status="QUEUED", updated_at=ago(hours=1), upload_dir=upload_dir
    )
    await add_user(db_session, is_demo=True, created_at=ago(hours=3))
    await add_refresh_token(db_session, standard, expires_at=ago(days=10))
    leftover = upload_dir / ".leftover.part"
    leftover.write_bytes(b"x")
    age_file(leftover, hours=3)
    await db_session.commit()

    first = await sweep(client)
    rows_after_first = {
        model.__name__: await count(db_session, model)
        for model in (User, RefreshToken, AuditJob, TransactionBatchEvaluation)
    }
    failed_after_first = (
        await db_session.execute(
            select(func.count()).select_from(AuditJob).where(AuditJob.status == "FAILED")
        )
    ).scalar_one()
    second = await sweep(client)

    assert counters(first) == {
        "recovered_audit_jobs": 1,
        "recovered_batch_evaluations": 1,
        "deleted_demo_users": 1,
        "deleted_audit_jobs": 3,
        "deleted_batch_evaluations": 3,
        "deleted_refresh_tokens": 1,
        "deleted_local_files": 1,
    }
    assert counters(second) == NOTHING_SWEPT
    assert {
        model.__name__: await count(db_session, model)
        for model in (User, RefreshToken, AuditJob, TransactionBatchEvaluation)
    } == rows_after_first
    assert (
        await db_session.execute(
            select(func.count()).select_from(AuditJob).where(AuditJob.status == "FAILED")
        )
    ).scalar_one() == failed_after_first
