"""The Ruling 3 smoke-test harness (`scripts/vertex_smoke_test.py`) follows the service defaults.

DB-free and offline: the harness is loaded from its file (it is not a package) and driven in its
`--dry-run` mode, which replaces Vertex AI with a canned reply.
"""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.core.config import Settings
from app.models.base import ProseLanguage
from app.services import batch_anomaly_service as svc

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "vertex_smoke_test.py"


@pytest.fixture(scope="module")
def harness() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vertex_smoke_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "ENV": "local",
        "DATABASE_URL": "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis",
        "JWT_SECRET_KEY": "x" * 48,
        "VERTEX_AI_ENABLED": True,
        "GCP_PROJECT_ID": "dry-run",
    }
    values.update(overrides)
    return Settings(**values)


class SteppingClock:
    """Stands in for the harness's `time` module: every reading is `step` seconds later."""

    def __init__(self, step: float) -> None:
        self._now = 0.0
        self._step = step

    def perf_counter(self) -> float:
        self._now += self._step
        return self._now


def dry_run(
    harness: ModuleType, config: Settings, language: ProseLanguage = "en"
) -> dict[str, Any]:
    sample = svc.SAMPLE_BATCHES[0]
    result: dict[str, Any] = harness.run(
        sample.batch_name,
        sample.currency,
        sample.transactions(),
        config,
        dry_run=True,
        language=language,
    )
    return result


def test_the_harness_runs_the_default_model_in_the_default_location(harness: ModuleType) -> None:
    assert harness.MODEL == "gemini-4-hydrogen"
    assert harness.DEFAULT_LOCATION == "global"


def test_a_dry_run_reports_the_latency_check_against_the_limit(harness: ModuleType) -> None:
    checks = dry_run(harness, settings())["checks"]

    assert set(checks) == {
        "single_attempt",
        "finish_reason_stop",
        "no_max_tokens",
        "latency_under_limit",
        "reconciled_cleanly",
    }
    assert all(checks.values())


@pytest.mark.parametrize(("timeout", "within"), [(1.0, False), (2.0, False), (3.0, True)])
def test_the_latency_check_uses_the_run_s_vertex_timeout(
    harness: ModuleType, monkeypatch: pytest.MonkeyPatch, timeout: float, within: bool
) -> None:
    # SC-004: each attempt must end within the per-attempt timeout the run itself uses, which a
    # VERTEX_TIMEOUT_SECONDS environment variable can change; every attempt here takes 2 s.
    monkeypatch.setattr(harness, "time", SteppingClock(step=2.0))

    result = dry_run(harness, settings(VERTEX_TIMEOUT_SECONDS=timeout))

    assert [attempt["seconds"] for attempt in result["attempts"]] == [2.0]
    assert result["checks"]["latency_under_limit"] is within


def test_the_model_flag_wins_over_the_environment_and_the_default(
    harness: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VERTEX_MODEL_NAME", "gemini-from-env")

    assert harness.resolve_model(" gemini-from-flag ") == "gemini-from-flag"
    assert harness.resolve_model(None) == "gemini-from-env"
    assert harness.resolve_model("  ") == "gemini-from-env"
    monkeypatch.setenv("VERTEX_MODEL_NAME", " ")
    assert harness.resolve_model(None) == "gemini-4-hydrogen"


def test_the_location_flag_wins_then_vertex_ai_location_then_gcp_location(
    harness: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VERTEX_AI_LOCATION", "us")
    monkeypatch.setenv("GCP_LOCATION", "eu")

    assert harness.resolve_location("asia") == "asia"
    assert harness.resolve_location(None) == "us"
    monkeypatch.delenv("VERTEX_AI_LOCATION")
    assert harness.resolve_location(None) == "eu"
    monkeypatch.setenv("GCP_LOCATION", "")
    assert harness.resolve_location(None) == "global"


@pytest.mark.parametrize(("language", "exposure"), [("en", "283,900.00"), ("pt-BR", "283.900,00")])
def test_a_dry_run_writes_a_batch_and_a_report_in_the_language_asked_for(
    harness: ModuleType, language: ProseLanguage, exposure: str
) -> None:
    batch = dry_run(harness, settings(), language)
    report = harness.run_report(settings(), dry_run=True, language=language)

    for result in (batch, report):
        assert result["language"] == language
        assert all(result["checks"].values()), result
        assert result["guard"]["refused"] == []
        assert result["guard"]["figures_read"] > 0
    assert exposure in report["raw_reply"]


def test_the_harness_lists_every_figure_the_guard_would_refuse(
    harness: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An English reply to a Portuguese request: its figures are in the other language's format.
    canned = harness.canned_reply
    monkeypatch.setattr(harness, "canned_reply", lambda contents, _language: canned(contents, "en"))

    report = harness.run_report(settings(), dry_run=True, language="pt-BR")

    assert report["checks"]["reconciled_cleanly"] is False
    assert report["language"] == "en"
    assert [item["figure"] for item in report["guard"]["refused"]] == ["283,900.00"]
    assert any("unverified" in message for message in report["service_log"])


def test_the_command_runs_three_batches_and_a_report_in_one_language(
    harness: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["vertex_smoke_test", "--dry-run", "--language", "pt-BR"])

    assert harness.main() == 0

    output = capsys.readouterr().out
    assert "language: pt-BR" in output
    assert output.count("\n=== ") == 4
    assert "All checks passed for 3 batches and 1 report." in output
