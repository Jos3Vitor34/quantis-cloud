"""Both advisors on the real google-genai client, with a local server in the place of Vertex AI.

The other tests raise the SDK's errors by hand, so they cannot notice that a new version raises
other ones, or that it retries by itself.
"""

import json
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

import google.auth
import pytest
from google.oauth2.credentials import Credentials

from app.core.config import Settings
from app.services.batch_anomaly_service import VertexAIBatchAdvisor
from app.services.executive_report_service import AdvisorUnavailableError, VertexAIAdvisor

ADVISORS = [VertexAIAdvisor, VertexAIBatchAdvisor]
pytestmark = pytest.mark.parametrize("advisor_class", ADVISORS)


class RefusingServer(ThreadingHTTPServer):
    """Answers every request with the same error status, and counts them."""

    def __init__(self, status: int) -> None:
        super().__init__(("127.0.0.1", 0), _Refusal)
        self.status = status
        self.requests = 0


class _Refusal(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        server = cast(RefusingServer, self.server)
        server.requests += 1
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"error": {"code": server.status, "message": "Refused."}}).encode()
        self.send_response(server.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        """Quiet: the default writes each request to stderr."""


@contextmanager
def refusing_server(status: int) -> Iterator[RefusingServer]:
    with RefusingServer(status) as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


@pytest.fixture(autouse=True)
def fake_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    credentials = Credentials(token="not-a-token")  # type: ignore[no-untyped-call]
    monkeypatch.setattr(google.auth, "default", lambda **_kwargs: (credentials, "quantis-test"))


def permits_spent(advisor_class: Any, **overrides: Any) -> int:
    """How many attempts a call that never succeeds asks for, out of the three it may make."""
    spent = 0

    def permit() -> bool:
        nonlocal spent
        spent += 1
        return True

    values: dict[str, Any] = {
        "VERTEX_AI_ENABLED": True,
        "GCP_PROJECT_ID": "quantis-test",
        "VERTEX_MAX_RETRIES": 3,
        **overrides,
    }
    advisor = advisor_class(
        Settings(_env_file=None, **values),
        sleep=lambda _seconds: None,
        jitter=lambda: 0.0,
        permit=permit,
    )
    with pytest.raises(AdvisorUnavailableError):
        advisor.synthesize("prompt")
    return spent


def test_a_timeout_of_the_sdk_is_retried(
    advisor_class: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # It takes connections and never answers. Permits are counted, not connections: on a slow
    # machine the timeout may come while connecting.
    with socket.create_server(("127.0.0.1", 0)) as silent:
        port = silent.getsockname()[1]
        monkeypatch.setenv("GOOGLE_VERTEX_BASE_URL", f"http://127.0.0.1:{port}")

        assert permits_spent(advisor_class, VERTEX_TIMEOUT_SECONDS=0.2) == 3


@pytest.mark.parametrize("status", [429, 503])
def test_the_sdk_sends_one_request_per_permit(
    advisor_class: Any, status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The daily ceiling counts permits (specs/domain.md section 2.10). An SDK that retried by
    # itself would make calls nobody counts.
    with refusing_server(status) as server:
        monkeypatch.setenv("GOOGLE_VERTEX_BASE_URL", f"http://127.0.0.1:{server.server_port}")

        assert permits_spent(advisor_class) == 3
        assert server.requests == 3
