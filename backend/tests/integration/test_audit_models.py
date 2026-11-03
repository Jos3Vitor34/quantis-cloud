"""T007/T008: `audit_jobs` / `anomalies` constraints and cascades as enforced by PostgreSQL."""

import uuid
from typing import Any

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Anomaly, AuditJob, User


async def _user(session: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@quantis.io", hashed_password="$argon2id$x")
    session.add(user)
    await session.flush()
    return user


def _job(user_id: uuid.UUID | None, **overrides: Any) -> AuditJob:
    values: dict[str, Any] = {
        "user_id": user_id,
        "filename": "ledger.csv",
        "file_format": "CSV",
        "file_size_bytes": 1024,
        **overrides,
    }
    return AuditJob(**values)


def _anomaly(job_id: uuid.UUID, **overrides: Any) -> Anomaly:
    values: dict[str, Any] = {
        "audit_job_id": job_id,
        "anomaly_type": "OUTLIER_IQR",
        "severity": "HIGH",
        "row_index": 55,
        "column_name": "amount",
        "observed_value": "98000.00",
        "expected_or_threshold": "[-120.5, 4500.0]",
        "details": {"iqr_lower": -120.5, "iqr_upper": 4500.0},
        **overrides,
    }
    return Anomaly(**values)


async def _count(session: AsyncSession, model: type[AuditJob] | type[Anomaly]) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def _assert_rejected(session: AsyncSession, row: AuditJob | Anomaly) -> None:
    async with session.begin_nested():
        session.add(row)
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_new_job_gets_spec_defaults(db_session: AsyncSession) -> None:
    user = await _user(db_session)
    job = _job(user.id)
    db_session.add(job)
    await db_session.flush()

    assert isinstance(job.id, uuid.UUID)
    assert job.is_sample is False
    assert job.status == "PENDING"
    assert job.anomaly_count == 0
    assert job.row_count is None
    assert job.column_count is None
    assert job.metadata_summary is None
    assert job.key_columns is None
    assert job.error_message is None
    assert job.completed_at is None
    assert job.created_at.tzinfo is not None
    assert job.updated_at.tzinfo is not None


async def test_jsonb_columns_round_trip(db_session: AsyncSession) -> None:
    user = await _user(db_session)
    summary: dict[str, Any] = {
        "sheet_name": None,
        "sanitized_headers": ["amount"],
        "anomaly_counts_by_type": {},
    }
    job = _job(user.id, metadata_summary=summary)
    db_session.add(job)
    await db_session.flush()
    anomaly = _anomaly(job.id)
    db_session.add(anomaly)
    await db_session.flush()
    job_id, anomaly_id = job.id, anomaly.id
    db_session.expire_all()

    stored_job = await db_session.get(AuditJob, job_id)
    stored_anomaly = await db_session.get(Anomaly, anomaly_id)

    assert stored_job is not None
    assert stored_job.metadata_summary == summary
    assert stored_anomaly is not None
    assert stored_anomaly.details == {"iqr_lower": -120.5, "iqr_upper": 4500.0}


async def _key_columns_row(session: AsyncSession, job_id: uuid.UUID) -> tuple[Any, bool]:
    """The stored `key_columns` value and whether it is SQL NULL (not JSON `null`)."""
    row = (
        await session.execute(
            text("SELECT key_columns, key_columns IS NULL FROM audit_jobs WHERE id = :id"),
            {"id": job_id},
        )
    ).one()
    return row[0], row[1]


async def test_key_columns_round_trip_as_a_jsonb_list(db_session: AsyncSession) -> None:
    user = await _user(db_session)
    job = _job(user.id, key_columns=["invoice_id", "vendor"])
    db_session.add(job)
    await db_session.flush()
    job_id = job.id
    db_session.expire_all()

    stored = await db_session.get(AuditJob, job_id)

    assert stored is not None
    assert stored.key_columns == ["invoice_id", "vendor"]
    assert await _key_columns_row(db_session, job_id) == (["invoice_id", "vendor"], False)


@pytest.mark.parametrize("overrides", [{}, {"key_columns": None}], ids=["omitted", "explicit-none"])
async def test_absent_key_columns_are_stored_as_sql_null(
    db_session: AsyncSession, overrides: dict[str, Any]
) -> None:
    user = await _user(db_session)
    job = _job(user.id, **overrides)
    db_session.add(job)
    await db_session.flush()

    assert await _key_columns_row(db_session, job.id) == (None, True)


async def test_shared_sample_job_has_no_owner(db_session: AsyncSession) -> None:
    db_session.add(_job(None, is_sample=True))
    await db_session.flush()

    assert await _count(db_session, AuditJob) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"file_format": "PDF"},
        {"status": "QUEUED"},
        {"file_size_bytes": 0},
        {"row_count": -1},
        {"column_count": -1},
        {"anomaly_count": -1},
    ],
)
async def test_job_rejects_values_outside_the_data_model(
    db_session: AsyncSession, overrides: dict[str, Any]
) -> None:
    user = await _user(db_session)

    await _assert_rejected(db_session, _job(user.id, **overrides))


async def test_user_uploaded_job_must_have_an_owner(db_session: AsyncSession) -> None:
    await _assert_rejected(db_session, _job(None, is_sample=False))


async def test_sample_job_must_not_have_an_owner(db_session: AsyncSession) -> None:
    user = await _user(db_session)

    await _assert_rejected(db_session, _job(user.id, is_sample=True))


@pytest.mark.parametrize(
    "overrides",
    [
        {"anomaly_type": "TYPO"},
        {"severity": "SEVERE"},
        {"row_index": 0},
    ],
)
async def test_anomaly_rejects_values_outside_the_data_model(
    db_session: AsyncSession, overrides: dict[str, Any]
) -> None:
    user = await _user(db_session)
    job = _job(user.id)
    db_session.add(job)
    await db_session.flush()

    await _assert_rejected(db_session, _anomaly(job.id, **overrides))


async def test_column_level_anomaly_may_omit_row_and_column(db_session: AsyncSession) -> None:
    user = await _user(db_session)
    job = _job(user.id)
    db_session.add(job)
    await db_session.flush()
    db_session.add(
        _anomaly(job.id, anomaly_type="BENFORD_VIOLATION", row_index=None, column_name=None)
    )
    await db_session.flush()

    assert await _count(db_session, Anomaly) == 1


async def test_deleting_a_user_cascades_to_jobs_and_anomalies_but_keeps_samples(
    db_session: AsyncSession,
) -> None:
    user = await _user(db_session)
    owned = _job(user.id)
    sample = _job(None, is_sample=True)
    db_session.add_all([owned, sample])
    await db_session.flush()
    db_session.add_all([_anomaly(owned.id), _anomaly(sample.id)])
    await db_session.flush()
    sample_id = sample.id

    await db_session.execute(delete(User).where(User.id == user.id))

    remaining_jobs = (await db_session.execute(select(AuditJob.id))).scalars().all()
    remaining_anomalies = (await db_session.execute(select(Anomaly.audit_job_id))).scalars().all()
    assert remaining_jobs == [sample_id]
    assert remaining_anomalies == [sample_id]


async def test_deleting_a_job_cascades_to_its_anomalies(db_session: AsyncSession) -> None:
    user = await _user(db_session)
    job = _job(user.id)
    db_session.add(job)
    await db_session.flush()
    db_session.add_all([_anomaly(job.id), _anomaly(job.id, row_index=56)])
    await db_session.flush()

    await db_session.execute(delete(AuditJob).where(AuditJob.id == job.id))

    assert await _count(db_session, Anomaly) == 0
