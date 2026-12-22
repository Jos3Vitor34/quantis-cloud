"""Polish P9: demo samples carry a seed version; seeding replaces samples of an older one."""

import uuid
from typing import Any

import pytest
from sqlalchemy import event, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Anomaly,
    AuditJob,
    FlaggedTransactionAnomaly,
    TransactionBatchEvaluation,
    User,
)
from app.services import batch_anomaly_service, demo_seed


def unversioned_audit_id(filename: str) -> uuid.UUID:
    """How sample ids were derived before SAMPLE_SEED_VERSION existed."""
    return uuid.uuid5(demo_seed.SAMPLE_NAMESPACE, filename)


def unversioned_batch_id(batch_name: str) -> uuid.UUID:
    return uuid.uuid5(batch_anomaly_service.SAMPLE_NAMESPACE, batch_name)


async def add_user(db_session: AsyncSession) -> User:
    user = User(
        email=f"{uuid.uuid4()}@example.com", hashed_password="$argon2id$locked", is_demo=False
    )
    db_session.add(user)
    await db_session.flush()
    return user


async def insert_old_sample_audit(db_session: AsyncSession) -> uuid.UUID:
    job, anomalies = demo_seed._sample_rows()[0]
    old_id = unversioned_audit_id(job["filename"])
    await db_session.execute(insert(AuditJob).values({**job, "id": old_id}))
    await db_session.execute(
        insert(Anomaly).values(
            [{**row, "id": uuid.uuid4(), "audit_job_id": old_id} for row in anomalies[:1]]
        )
    )
    await db_session.commit()
    return old_id


async def insert_old_sample_batch(db_session: AsyncSession) -> uuid.UUID:
    batch, anomalies = batch_anomaly_service._sample_rows()[0]
    old_id = unversioned_batch_id(batch["batch_name"])
    await db_session.execute(insert(TransactionBatchEvaluation).values({**batch, "id": old_id}))
    await db_session.execute(
        insert(FlaggedTransactionAnomaly).values(
            [{**row, "id": uuid.uuid4(), "batch_evaluation_id": old_id} for row in anomalies[:1]]
        )
    )
    await db_session.commit()
    return old_id


async def count(db_session: AsyncSession, model: Any, *conditions: Any) -> int:
    db_session.expire_all()
    total = await db_session.scalar(select(func.count()).select_from(model).where(*conditions))
    assert total is not None  # COUNT(*) always returns a row
    return int(total)


async def test_seeding_replaces_sample_audits_of_an_older_seed_version(
    db_session: AsyncSession,
) -> None:
    user = await add_user(db_session)
    own_job = AuditJob(
        user_id=user.id,
        is_sample=False,
        filename="mine.csv",
        file_format="CSV",
        file_size_bytes=10,
        status="COMPLETED",
    )
    db_session.add(own_job)
    await db_session.flush()
    own_id = own_job.id
    old_id = await insert_old_sample_audit(db_session)

    await demo_seed.ensure_demo_sample_audits(db_session)

    assert await count(db_session, AuditJob, AuditJob.id == old_id) == 0
    assert await count(db_session, Anomaly, Anomaly.audit_job_id == old_id) == 0
    assert await count(db_session, AuditJob, AuditJob.id.in_(demo_seed.SAMPLE_JOB_IDS)) == 2
    assert await count(db_session, AuditJob, AuditJob.id == own_id) == 1


async def test_seeding_replaces_sample_batches_of_an_older_seed_version(
    db_session: AsyncSession,
) -> None:
    user = await add_user(db_session)
    batch, _ = batch_anomaly_service._sample_rows()[1]
    own_id = uuid.uuid4()
    await db_session.execute(
        insert(TransactionBatchEvaluation).values(
            {**batch, "id": own_id, "user_id": user.id, "is_sample": False}
        )
    )
    old_id = await insert_old_sample_batch(db_session)

    await batch_anomaly_service.ensure_demo_sample_batches(db_session)

    evaluations = TransactionBatchEvaluation
    assert await count(db_session, evaluations, evaluations.id == old_id) == 0
    flagged = FlaggedTransactionAnomaly
    assert await count(db_session, flagged, flagged.batch_evaluation_id == old_id) == 0
    current = evaluations.id.in_(batch_anomaly_service.SAMPLE_BATCH_IDS)
    assert await count(db_session, evaluations, current) == 2
    assert await count(db_session, evaluations, evaluations.id == own_id) == 1


@pytest.mark.parametrize(
    "ensure",
    [demo_seed.ensure_demo_sample_audits, batch_anomaly_service.ensure_demo_sample_batches],
    ids=["audits", "batches"],
)
async def test_seeding_is_a_read_when_every_sample_is_present(
    db_session: AsyncSession, ensure: Any
) -> None:
    await ensure(db_session)
    connection = await db_session.connection()
    statements: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        statements.append(statement)

    event.listen(connection.sync_connection, "before_cursor_execute", record)
    try:
        await ensure(db_session)
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", record)

    assert statements
    assert all(s.lstrip().upper().startswith("SELECT") for s in statements), statements


async def test_a_stale_sample_reinserted_beside_current_ones_is_removed(
    db_session: AsyncSession,
) -> None:
    # After a rollback, the previous revision re-inserts its unversioned samples while the
    # current ones are still present; the next seeding by the current code removes them.
    await demo_seed.ensure_demo_sample_audits(db_session)
    await batch_anomaly_service.ensure_demo_sample_batches(db_session)
    old_audit = await insert_old_sample_audit(db_session)
    old_batch = await insert_old_sample_batch(db_session)

    await demo_seed.ensure_demo_sample_audits(db_session)
    await batch_anomaly_service.ensure_demo_sample_batches(db_session)

    assert await count(db_session, AuditJob, AuditJob.id == old_audit) == 0
    evaluations = TransactionBatchEvaluation
    assert await count(db_session, evaluations, evaluations.id == old_batch) == 0
    assert await count(db_session, AuditJob, AuditJob.is_sample.is_(True)) == 2
    assert await count(db_session, evaluations, evaluations.is_sample.is_(True)) == 2
