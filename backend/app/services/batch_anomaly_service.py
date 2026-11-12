"""Transaction batch anomaly evaluation (feature 004).

Phase 4 (T017) holds only the asynchronous worker's entry point, so the task dispatcher and the
internal Cloud Tasks route have something to call. It is a placeholder that evaluates nothing:
T022 replaces its body with the real claim (PENDING to PROCESSING), evaluation and persistence,
keeping this signature. Until `POST /api/v1/batches` exists (T023) no batch can be created, so
there is nothing for it to skip.
"""

import logging
import uuid

logger = logging.getLogger(__name__)


async def process_batch_evaluation(
    batch_id: uuid.UUID, *, raise_on_claim_error: bool = False
) -> None:
    """Evaluate one PENDING transaction batch. Phase 4 placeholder: logs and returns.

    `raise_on_claim_error` is accepted for T022, where a claim that could not run (database
    unreachable) must raise so that Cloud Tasks redelivers the task.
    """
    logger.warning(
        "Batch evaluation %s was not processed: process_batch_evaluation is a Phase 4 no-op "
        "placeholder (T017) until T022 implements the worker",
        batch_id,
        extra={
            "event": "batch_evaluation_placeholder_noop",
            "batch_id": str(batch_id),
            "raise_on_claim_error": raise_on_claim_error,
            "placeholder_task": "T017",
            "implemented_by_task": "T022",
        },
    )
