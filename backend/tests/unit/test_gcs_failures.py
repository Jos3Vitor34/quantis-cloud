"""The GCS provider on the real storage client, with a failing local server in the place of Google.

The other tests raise the client's errors by hand, so they did not notice that an outage ends in
`RetryError`, which is not a `GoogleAPICallError`.
"""

import logging
import socket
import threading
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud.storage import Client
from google.cloud.storage.retry import DEFAULT_RETRY

from app.services import maintenance_service, storage_service
from app.services.storage_service import GCSStorageProvider, export_key, upload_key

JOB_ID = uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f")
SOURCE = upload_key(JOB_ID, "CSV")
WORKBOOK = export_key(JOB_ID)
# The client sends more than 8 MB as a resumable upload, which is another code path.
RESUMABLE_SIZE = 9 * 1024 * 1024

Operation = Callable[[GCSStorageProvider], Awaitable[object]]
OPERATIONS: dict[str, Operation] = {
    "save": lambda storage: storage.save(SOURCE, b"id,amount\n1,2\n"),
    "save-resumable": lambda storage: storage.save(SOURCE, b"0" * RESUMABLE_SIZE),
    "read": lambda storage: storage.read(SOURCE),
    "delete": lambda storage: storage.delete(SOURCE),
    "sign": lambda storage: storage.signed_download_url(WORKBOOK, download_filename="a.xlsx"),
}
every_operation = pytest.mark.parametrize("operation", OPERATIONS.values(), ids=OPERATIONS)


class FailingServer(ThreadingHTTPServer):
    """Answers every request with `status`, or never answers when it is None."""

    def __init__(self, status: int | None) -> None:
        super().__init__(("127.0.0.1", 0), _Failure)
        self.status = status
        self.closing = threading.Event()
        self.deleted: list[str] = []


class _Failure(BaseHTTPRequestHandler):
    def _fail(self) -> None:
        server = cast(FailingServer, self.server)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if server.status is None:
            server.closing.wait()
            return
        self.send_response(server.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = do_PUT = _fail

    def do_DELETE(self) -> None:
        cast(FailingServer, self.server).deleted.append(self.path.rsplit("/", 1)[-1].split("?")[0])
        self._fail()

    def log_message(self, *_args: Any) -> None:
        """Quiet: the default writes each request to stderr."""


@contextmanager
def failing_server(status: int | None) -> Iterator[FailingServer]:
    with FailingServer(status) as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            yield server
        finally:
            server.closing.set()
            server.shutdown()


def provider_on(port: int) -> GCSStorageProvider:
    client = Client(
        project="quantis-test",
        credentials=AnonymousCredentials(),  # type: ignore[no-untyped-call]
        client_options={"api_endpoint": f"http://127.0.0.1:{port}"},
    )
    return GCSStorageProvider("quantis-uploads-test", client=client)


@pytest.fixture
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same calls with limits that a test can wait for."""
    monkeypatch.setattr(storage_service, "_SEND_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(storage_service, "_ANSWER_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(storage_service, "_RETRY", DEFAULT_RETRY.with_timeout(0.3))


async def assert_storage_failure(operation: Operation, storage: GCSStorageProvider) -> None:
    with pytest.raises(OSError, match="GCS") as excinfo:
        await operation(storage)
    # A missing object has its own meaning: an outage must never pass for one.
    assert not isinstance(excinfo.value, FileNotFoundError)
    assert excinfo.value.__cause__ is not None


@every_operation
@pytest.mark.parametrize("status", [503, 429, 403, None], ids=["503", "429", "403", "silent"])
@pytest.mark.usefixtures("impatient")
async def test_a_failing_storage_is_an_os_error(operation: Operation, status: int | None) -> None:
    with failing_server(status) as server:
        await assert_storage_failure(operation, provider_on(server.server_port))


@every_operation
@pytest.mark.usefixtures("impatient")
async def test_an_unreachable_storage_is_an_os_error(operation: Operation) -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]

    await assert_storage_failure(operation, provider_on(port))


@pytest.mark.parametrize("name", ["read", "sign"])
async def test_a_missing_object_is_a_missing_file(name: str) -> None:
    with failing_server(404) as server, pytest.raises(FileNotFoundError):
        await OPERATIONS[name](provider_on(server.server_port))


async def test_deleting_a_missing_object_is_not_an_error() -> None:
    with failing_server(404) as server:
        await OPERATIONS["delete"](provider_on(server.server_port))


@pytest.mark.parametrize("name", ["save", "save-resumable"])
async def test_a_missing_bucket_is_a_storage_failure(name: str) -> None:
    with failing_server(404) as server:
        await assert_storage_failure(OPERATIONS[name], provider_on(server.server_port))


@pytest.mark.usefixtures("impatient")
async def test_the_sweep_goes_past_the_files_it_cannot_delete(
    caplog: pytest.LogCaptureFixture,
) -> None:
    keys = [upload_key(uuid.UUID(int=n), "CSV") for n in range(1, 4)]

    with failing_server(403) as server, caplog.at_level(logging.WARNING):
        await maintenance_service._delete_files(provider_on(server.server_port), keys)

    assert server.deleted == keys
    assert [key for key in keys if key in caplog.text] == keys
