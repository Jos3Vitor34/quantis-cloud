"""Both Vertex AI advisors ask permission before each attempt (specs/domain.md section 2.10)."""

from collections.abc import Callable
from typing import Any

import pytest
from google.genai import errors

from app.core.config import Settings
from app.services.batch_anomaly_service import VertexAIBatchAdvisor
from app.services.executive_report_service import (
    AdvisorUnavailableError,
    DailyCeilingReachedError,
    VertexAIAdvisor,
)

ADVISORS = [VertexAIAdvisor, VertexAIBatchAdvisor]
pytestmark = pytest.mark.parametrize("advisor_class", ADVISORS)


class Script:
    """Records, in order, what an advisor does: ask, call the model, sleep."""

    def __init__(self, *, allowed: int) -> None:
        self.allowed = allowed
        self.events: list[str] = []
        self.models = self

    def permit(self) -> bool:
        self.events.append("ask")
        self.allowed -= 1
        return self.allowed >= 0

    def generate_content(self, **_kwargs: Any) -> Any:
        self.events.append("call")
        raise errors.ServerError(503, {"error": {"message": "overloaded"}})

    def sleep(self, _seconds: float) -> None:
        self.events.append("sleep")


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "VERTEX_AI_ENABLED": True,
        "GCP_PROJECT_ID": "quantis-test",
        "VERTEX_MAX_RETRIES": 3,
        **overrides,
    }
    return Settings(_env_file=None, **values)


def advisor_with(
    advisor_class: Any,
    script: Script,
    *,
    client_factory: Callable[[Settings], Any] | None = None,
    **overrides: Any,
) -> Any:
    return advisor_class(
        settings(**overrides),
        client_factory=client_factory or (lambda _: script),
        sleep=script.sleep,
        jitter=lambda: 0.0,
        permit=script.permit,
    )


def test_every_attempt_asks_first_and_a_retry_asks_again(advisor_class: Any) -> None:
    script = Script(allowed=10)

    with pytest.raises(AdvisorUnavailableError):
        advisor_with(advisor_class, script).synthesize("prompt")

    assert script.events == ["ask", "call", "sleep", "ask", "call", "sleep", "ask", "call"]


def test_a_refusal_ends_at_once_without_a_call_or_a_retry(advisor_class: Any) -> None:
    script = Script(allowed=0)

    with pytest.raises(DailyCeilingReachedError):
        advisor_with(advisor_class, script).synthesize("prompt")

    assert script.events == ["ask"]


def test_the_ceiling_can_be_reached_between_two_attempts(advisor_class: Any) -> None:
    script = Script(allowed=1)

    with pytest.raises(DailyCeilingReachedError):
        advisor_with(advisor_class, script).synthesize("prompt")

    assert script.events == ["ask", "call", "sleep", "ask"]


def test_a_disabled_advisor_never_asks(advisor_class: Any) -> None:
    script = Script(allowed=10)

    with pytest.raises(AdvisorUnavailableError):
        advisor_with(advisor_class, script, VERTEX_AI_ENABLED=False).synthesize("prompt")

    assert script.events == []


def test_a_client_that_cannot_be_created_spends_nothing(advisor_class: Any) -> None:
    script = Script(allowed=10)

    def no_credentials(_settings: Settings) -> Any:
        raise RuntimeError("no Application Default Credentials")

    with pytest.raises(AdvisorUnavailableError):
        advisor_with(advisor_class, script, client_factory=no_credentials).synthesize("prompt")

    assert script.events == []
