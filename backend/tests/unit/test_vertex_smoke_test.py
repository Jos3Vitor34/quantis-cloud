"""The Ruling 3 smoke-test harness (`scripts/vertex_smoke_test.py`) follows the service defaults.

DB-free and offline: the harness is loaded from its file (it is not a package) and driven in its
`--dry-run` mode, which replaces Vertex AI with a canned reply.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from app.core.config import Settings
from app.services import batch_anomaly_service as svc

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "vertex_smoke_test.py"


@pytest.fixture(scope="module")
def harness() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vertex_smoke_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings() -> Settings:
    return Settings(
        ENV="local",
        DATABASE_URL="postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis",
        JWT_SECRET_KEY="x" * 48,
        VERTEX_AI_ENABLED=True,
        GCP_PROJECT_ID="dry-run",
    )


def test_the_harness_runs_the_default_model_in_the_default_location(harness: ModuleType) -> None:
    assert harness.MODEL == "gemini-4-hydrogen"
    assert harness.DEFAULT_LOCATION == "global"


def test_the_latency_limit_is_the_per_attempt_vertex_timeout(harness: ModuleType) -> None:
    # SC-004: each attempt is bounded by VERTEX_TIMEOUT_SECONDS (35 s for gemini-4-hydrogen).
    assert harness.LATENCY_LIMIT_SECONDS == 35.0
    assert Settings.model_fields["VERTEX_TIMEOUT_SECONDS"].default == harness.LATENCY_LIMIT_SECONDS


def test_a_dry_run_reports_the_latency_check_against_the_limit(harness: ModuleType) -> None:
    sample = svc.SAMPLE_BATCHES[0]

    result = harness.run(
        sample.batch_name, sample.currency, sample.transactions(), settings(), dry_run=True
    )

    checks = result["checks"]
    assert set(checks) == {
        "single_attempt",
        "finish_reason_stop",
        "no_max_tokens",
        "latency_under_limit",
        "reconciled_cleanly",
    }
    assert all(checks.values())
