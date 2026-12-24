"""Feature 004 T005: batch evaluation constraints and cascades as enforced by PostgreSQL."""

import uuid
from typing import Any

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import FlaggedTransactionAnomaly, TransactionBatchEvaluation, User


async def _user(session: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@quantis.io", hashed_password="$argon2id$x")
    session.add(user)
    await session.flush()
    return user


def _batch(user_id: uuid.UUID | None, **overrides: Any) -> TransactionBatchEvaluation:
    values: dict[str, Any] = {
        "user_id": user_id,
        "batch_name": "Q4_2026_Wire_Disbursements_Batch",
        "total_transactions": 6,
        **overrides,
    }
    return TransactionBatchEvaluation(**values)


def _flagged(batch_id: uuid.UUID | None = None, **overrides: Any) -> FlaggedTransactionAnomaly:
    values: dict[str, Any] = {
        "transaction_id": "TXN-005",
        "row_index": 5,
        "anomaly_category": "AMOUNT_OUTLIER",
        "severity": "HIGH",
        "confidence_score": 0.85,
        "amount": 85000.0,
        "counterparty": "Offshore Advisory Ltd",
        "transaction_timestamp": "2026-10-15T10:00:00Z",
        "audit_flags": ["STATISTICAL_AMOUNT_OUTLIER"],
        "explanation": "The amount is far above the rest of the batch.",
        **overrides,
    }
    if batch_id is not None:
        values["batch_evaluation_id"] = batch_id
    return FlaggedTransactionAnomaly(**values)


async def _saved_batch(session: AsyncSession, **overrides: Any) -> TransactionBatchEvaluation:
    user = await _user(session)
    batch = _batch(user.id, **overrides)
    session.add(batch)
    await session.flush()
    return batch


async def _count(
    session: AsyncSession,
    model: type[TransactionBatchEvaluation] | type[FlaggedTransactionAnomaly],
) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def _assert_rejected(
    session: AsyncSession, row: TransactionBatchEvaluation | FlaggedTransactionAnomaly
) -> None:
    async with session.begin_nested():
        session.add(row)
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_a_new_batch_gets_the_data_model_defaults(db_session: AsyncSession) -> None:
    batch = await _saved_batch(db_session)

    assert isinstance(batch.id, uuid.UUID)
    assert batch.is_sample is False
    assert batch.status == "COMPLETED"
    assert batch.evaluation_mode == "DETERMINISTIC_FALLBACK"
    assert batch.is_fallback is True
    assert batch.model_name == "deterministic-fallback-v1"
    assert batch.currency == "USD"
    assert batch.total_monetary_volume == 0.0
    assert batch.total_anomalous_exposure == 0.0
    assert batch.batch_risk_score == 0.0
    assert batch.risk_tier == "LOW"
    assert batch.anomaly_count == 0
    assert batch.summary_narrative == ""
    assert batch.language == "en"
    assert batch.storage_key is None
    assert batch.error_message is None
    assert batch.completed_at is None
    assert batch.created_at.tzinfo is not None
    assert batch.updated_at.tzinfo is not None


async def test_a_row_inserted_without_the_orm_gets_the_same_defaults(
    db_session: AsyncSession,
) -> None:
    # The demo sample seed inserts with ON CONFLICT DO NOTHING, bypassing Python-side defaults.
    batch_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO transaction_batch_evaluations (id, is_sample, batch_name, "
            "total_transactions) VALUES (:id, true, 'Sample batch', 3)"
        ),
        {"id": batch_id},
    )

    row = (
        (
            await db_session.execute(
                text("SELECT * FROM transaction_batch_evaluations WHERE id = :id"),
                {"id": batch_id},
            )
        )
        .mappings()
        .one()
    )

    assert row["user_id"] is None
    assert (row["status"], row["evaluation_mode"], row["is_fallback"]) == (
        "COMPLETED",
        "DETERMINISTIC_FALLBACK",
        True,
    )
    assert (row["model_name"], row["currency"], row["risk_tier"]) == (
        "deterministic-fallback-v1",
        "USD",
        "LOW",
    )
    assert (
        row["total_monetary_volume"],
        row["total_anomalous_exposure"],
        row["batch_risk_score"],
        row["anomaly_count"],
        row["summary_narrative"],
        row["language"],
    ) == (0.0, 0.0, 0.0, 0, "", "en")
    assert row["created_at"] is not None
    assert row["updated_at"] is not None


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "PENDING"},
        {"evaluation_mode": "HYBRID"},
        {"risk_tier": "HIGH"},
        {"language": "pt"},
        {"total_transactions": 0},
        {"total_transactions": 1001},
        {"total_monetary_volume": -0.01},
        {"total_anomalous_exposure": -0.01},
        {"batch_risk_score": -0.01},
        {"batch_risk_score": 100.01},
        {"anomaly_count": -1},
    ],
)
async def test_a_batch_rejects_values_outside_the_data_model(
    db_session: AsyncSession, overrides: dict[str, Any]
) -> None:
    user = await _user(db_session)

    await _assert_rejected(db_session, _batch(user.id, **overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        {"total_transactions": 1},
        {"total_transactions": 1000},
        {"batch_risk_score": 0.0},
        {"batch_risk_score": 100.0},
        {"status": "QUEUED", "storage_key": f"{uuid.uuid4()}.batch.json"},
    ],
)
async def test_a_batch_accepts_the_data_model_bounds(
    db_session: AsyncSession, overrides: dict[str, Any]
) -> None:
    batch = await _saved_batch(db_session, **overrides)

    for name, value in overrides.items():
        assert getattr(batch, name) == value


async def test_a_shared_sample_batch_has_no_owner(db_session: AsyncSession) -> None:
    db_session.add(_batch(None, is_sample=True))
    await db_session.flush()

    assert await _count(db_session, TransactionBatchEvaluation) == 1


async def test_a_submitted_batch_must_have_an_owner(db_session: AsyncSession) -> None:
    await _assert_rejected(db_session, _batch(None, is_sample=False))


async def test_a_sample_batch_must_not_have_an_owner(db_session: AsyncSession) -> None:
    user = await _user(db_session)

    await _assert_rejected(db_session, _batch(user.id, is_sample=True))


@pytest.mark.parametrize(
    "overrides",
    [
        {"anomaly_category": "OUTLIER_IQR"},
        {"severity": "SEVERE"},
        {"confidence_score": -0.0001},
        {"confidence_score": 1.0001},
        {"row_index": 0},
    ],
)
async def test_a_flagged_anomaly_rejects_values_outside_the_data_model(
    db_session: AsyncSession, overrides: dict[str, Any]
) -> None:
    batch = await _saved_batch(db_session)

    await _assert_rejected(db_session, _flagged(batch.id, **overrides))


async def test_a_flagged_anomaly_needs_an_existing_batch(db_session: AsyncSession) -> None:
    await _assert_rejected(db_session, _flagged(uuid.uuid4()))


async def test_audit_flags_round_trip_and_default_to_an_empty_list(
    db_session: AsyncSession,
) -> None:
    batch = await _saved_batch(db_session)
    flags = ["STATISTICAL_AMOUNT_OUTLIER", "HIGH_VALUE_WIRE_SPIKE"]
    flagged = _flagged(batch.id, audit_flags=flags, confidence_score=1.0)
    values = {
        column.name: getattr(_flagged(batch.id), column.name)
        for column in FlaggedTransactionAnomaly.__table__.columns
        if column.name not in {"id", "audit_flags", "created_at"}
    }
    without_flags = FlaggedTransactionAnomaly(**values)
    db_session.add_all([flagged, without_flags])
    await db_session.flush()
    flagged_id, without_flags_id = flagged.id, without_flags.id
    db_session.expire_all()

    stored = await db_session.get(FlaggedTransactionAnomaly, flagged_id)
    stored_without_flags = await db_session.get(FlaggedTransactionAnomaly, without_flags_id)

    assert stored is not None
    assert stored.audit_flags == flags
    assert stored.confidence_score == 1.0
    assert stored.created_at.tzinfo is not None
    assert stored_without_flags is not None
    assert stored_without_flags.audit_flags == []


async def test_anomalies_added_through_the_batch_are_saved_and_loaded_with_it(
    db_session: AsyncSession,
) -> None:
    user = await _user(db_session)
    batch = _batch(user.id, anomaly_count=2)
    batch.anomalies.extend([_flagged(), _flagged(transaction_id="TXN-006", row_index=6)])
    db_session.add(batch)
    await db_session.flush()
    batch_id = batch.id
    db_session.expire_all()

    stored = (
        await db_session.execute(
            select(TransactionBatchEvaluation)
            .where(TransactionBatchEvaluation.id == batch_id)
            .options(selectinload(TransactionBatchEvaluation.anomalies))
        )
    ).scalar_one()

    assert sorted(anomaly.transaction_id for anomaly in stored.anomalies) == ["TXN-005", "TXN-006"]
    assert {anomaly.batch_evaluation_id for anomaly in stored.anomalies} == {batch_id}


async def test_deleting_a_batch_cascades_to_its_anomalies(db_session: AsyncSession) -> None:
    batch = await _saved_batch(db_session)
    other = await _saved_batch(db_session)
    db_session.add_all([_flagged(batch.id), _flagged(batch.id, row_index=6), _flagged(other.id)])
    await db_session.flush()

    await db_session.execute(
        delete(TransactionBatchEvaluation).where(TransactionBatchEvaluation.id == batch.id)
    )

    assert await _count(db_session, TransactionBatchEvaluation) == 1
    assert await _count(db_session, FlaggedTransactionAnomaly) == 1


async def test_deleting_a_batch_through_the_orm_removes_its_unloaded_anomalies(
    db_session: AsyncSession,
) -> None:
    batch = await _saved_batch(db_session)
    db_session.add(_flagged(batch.id))
    await db_session.flush()
    batch_id = batch.id
    db_session.expire_all()
    stored = await db_session.get(TransactionBatchEvaluation, batch_id)
    assert stored is not None

    await db_session.delete(stored)
    await db_session.flush()

    assert await _count(db_session, FlaggedTransactionAnomaly) == 0


async def test_deleting_a_user_cascades_to_their_batches_and_anomalies(
    db_session: AsyncSession,
) -> None:
    batch = await _saved_batch(db_session)
    db_session.add(_flagged(batch.id))
    db_session.add(_batch(None, is_sample=True))
    await db_session.flush()

    await db_session.execute(delete(User).where(User.id == batch.user_id))

    assert await _count(db_session, TransactionBatchEvaluation) == 1  # the shared sample
    assert await _count(db_session, FlaggedTransactionAnomaly) == 0
