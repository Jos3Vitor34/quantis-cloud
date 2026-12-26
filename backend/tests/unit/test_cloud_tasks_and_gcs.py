"""T027: production cloud adapters (DB-free, no network).

- `storage_service`: export keys, `signed_download_url` (None for local storage), and the GCS
  provider (`save`, `read`, `delete`, 15-minute V4 GET signed URLs) against a fake bucket.
- `task_dispatcher`: `LocalTaskDispatcher` (FastAPI `BackgroundTasks`) vs `CloudTasksDispatcher`
  (an OIDC HTTP task), `get_task_dispatcher`, and `verify_cloud_tasks_oidc_token`.

The GCS client and the Cloud Tasks client are injected fakes, and Google's ID token check is
monkeypatched, so nothing here needs credentials or the network.
"""

import json
import logging
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import BackgroundTasks
from fastapi.security import HTTPAuthorizationCredentials
from google.api_core.exceptions import AlreadyExists, NotFound, ServiceUnavailable
from google.auth import exceptions as google_auth_exceptions
from google.auth.credentials import Signing
from google.cloud.storage.exceptions import DataCorruption, InvalidResponse
from google.oauth2 import id_token

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.services import audit_service, storage_service, task_dispatcher
from app.services.storage_service import (
    GCSStorageProvider,
    LocalStorageProvider,
    StorageProvider,
    export_key,
    get_storage_provider,
    upload_key,
)
from app.services.task_dispatcher import (
    CloudTasksDispatcher,
    LocalTaskDispatcher,
    TaskDispatcher,
    _CachedCertsRequest,
    get_task_dispatcher,
    verify_cloud_tasks_oidc_token,
)

JOB_ID = uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f")
BUCKET = "quantis-uploads-test"
RUNNER_EMAIL = "quantis-api-runner@quantis-test.iam.gserviceaccount.com"
INVOKER_EMAIL = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
QUEUE_PATH = "projects/quantis-test/locations/us-central1/queues/audit-jobs"
HANDLER_URL = "https://quantis-api-abc123-uc.a.run.app"
AUDIENCE = "https://quantis-api-abc123-uc.a.run.app"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "DATABASE_URL": "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis",
        "JWT_SECRET_KEY": "x" * 48,
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def not_on_cloud_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("K_SERVICE", raising=False)


# --- Fakes ---------------------------------------------------------------------------------------


class FakeBlob:
    def __init__(self, bucket: "FakeBucket", name: str) -> None:
        self.bucket = bucket
        self.name = name

    def upload_from_string(
        self, data: bytes, content_type: str | None = None, **limits: Any
    ) -> None:
        self.bucket.called("upload", limits)
        self.bucket.objects[self.name] = data
        self.bucket.content_types[self.name] = content_type

    def download_as_bytes(self, **limits: Any) -> bytes:
        self.bucket.called("download", limits)
        if self.name not in self.bucket.objects:
            raise NotFound(f"No such object: {self.bucket.name}/{self.name}")  # type: ignore[no-untyped-call]
        return self.bucket.objects[self.name]

    def delete(self, **limits: Any) -> None:
        self.bucket.called("delete", limits)
        if self.name not in self.bucket.objects:
            raise NotFound(f"No such object: {self.bucket.name}/{self.name}")  # type: ignore[no-untyped-call]
        del self.bucket.objects[self.name]

    def exists(self, **limits: Any) -> bool:
        self.bucket.called("exists", limits)
        return self.name in self.bucket.objects

    def generate_signed_url(self, **kwargs: Any) -> str:
        self.bucket.threads.add(threading.get_ident())
        self.bucket.signed.append({"blob": self.name, **kwargs})
        return f"https://storage.googleapis.com/{self.bucket.name}/{self.name}?X-Goog-Signature=f00"


class FakeBucket:
    def __init__(self, name: str) -> None:
        self.name = name
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str | None] = {}
        self.signed: list[dict[str, Any]] = []
        self.threads: set[int] = set()
        self.limits: dict[str, dict[str, Any]] = {}

    def called(self, operation: str, limits: dict[str, Any]) -> None:
        self.threads.add(threading.get_ident())
        self.limits[operation] = limits

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self, name)


class FakeStorageClient:
    def __init__(self) -> None:
        self.buckets: dict[str, FakeBucket] = {}

    def bucket(self, name: str) -> FakeBucket:
        return self.buckets.setdefault(name, FakeBucket(name))


class MetadataServerCredentials:
    """Like Cloud Run's Compute Engine credentials: no private key, so no local signing."""

    def __init__(self) -> None:
        self.token: str | None = None
        self.valid = False
        self.service_account_email = "default"
        self.refreshes = 0

    def refresh(self, request: object) -> None:
        self.refreshes += 1
        self.token = "ya29.metadata-server-token"
        self.valid = True
        self.service_account_email = RUNNER_EMAIL


class KeyFileCredentials(Signing):
    """A service account key: signs locally."""

    def sign_bytes(self, message: bytes) -> bytes:
        return b"signature"

    @property
    def signer_email(self) -> str:
        return RUNNER_EMAIL

    @property
    def signer(self) -> Any:
        return None


def gcs(credentials: object | None = None) -> tuple[GCSStorageProvider, FakeBucket]:
    client = FakeStorageClient()
    provider = GCSStorageProvider(
        BUCKET, client=client, credentials=credentials or MetadataServerCredentials()
    )
    return provider, client.bucket(BUCKET)


# --- Storage keys and the local provider -------------------------------------------------------


def test_the_export_key_is_derived_from_the_job_id_only() -> None:
    assert export_key(JOB_ID) == f"{JOB_ID}.export.xlsx"


@pytest.mark.parametrize(
    "key",
    [f"{JOB_ID}.csv", f"{JOB_ID}.xlsx", f"{JOB_ID}.export.xlsx"],
)
def test_upload_and_export_keys_are_valid_storage_keys(key: str, tmp_path: Path) -> None:
    assert LocalStorageProvider(tmp_path).path_for(key).name == key


@pytest.mark.parametrize(
    "key",
    [f"{JOB_ID}.export.csv", f"{JOB_ID}.EXPORT.xlsx", f"../{JOB_ID}.export.xlsx", "export.xlsx"],
)
def test_other_export_like_keys_are_rejected(key: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid storage key"):
        LocalStorageProvider(tmp_path).path_for(key)


async def test_local_storage_has_no_signed_download_urls(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)
    await storage.save(export_key(JOB_ID), b"PK\x03\x04")

    signed = await storage.signed_download_url(
        export_key(JOB_ID), download_filename="ledger_audit_report.xlsx", expires_seconds=900
    )

    assert signed is None


def test_both_providers_satisfy_the_storage_protocol(tmp_path: Path) -> None:
    provider, _ = gcs()

    assert isinstance(LocalStorageProvider(tmp_path), StorageProvider)
    assert isinstance(provider, StorageProvider)


# --- GCSStorageProvider --------------------------------------------------------------------------


async def test_gcs_save_then_read_round_trips_the_bytes() -> None:
    provider, bucket = gcs()

    await provider.save(upload_key(JOB_ID, "CSV"), b"id,amount\n1,2\n")

    assert bucket.objects == {f"{JOB_ID}.csv": b"id,amount\n1,2\n"}
    assert await provider.read(upload_key(JOB_ID, "CSV")) == b"id,amount\n1,2\n"


@pytest.mark.parametrize(
    ("key", "content_type"),
    [
        (f"{JOB_ID}.csv", "text/csv"),
        (f"{JOB_ID}.xlsx", XLSX_MEDIA_TYPE),
        (f"{JOB_ID}.export.xlsx", XLSX_MEDIA_TYPE),
    ],
)
async def test_gcs_objects_are_saved_with_their_media_type(key: str, content_type: str) -> None:
    provider, bucket = gcs()

    await provider.save(key, b"data")

    assert bucket.content_types[key] == content_type


async def test_gcs_read_of_a_missing_object_raises_file_not_found() -> None:
    provider, _ = gcs()

    with pytest.raises(FileNotFoundError):
        await provider.read(export_key(JOB_ID))


async def test_gcs_delete_removes_the_object() -> None:
    provider, bucket = gcs()
    await provider.save(upload_key(JOB_ID, "XLSX"), b"PK")

    await provider.delete(upload_key(JOB_ID, "XLSX"))

    assert bucket.objects == {}


async def test_gcs_delete_of_a_missing_object_is_a_no_op() -> None:
    provider, _ = gcs()

    await provider.delete(upload_key(JOB_ID, "XLSX"))


@pytest.mark.parametrize("operation", ["save", "read", "delete", "sign"])
async def test_gcs_rejects_keys_that_are_not_server_generated(operation: str) -> None:
    provider, bucket = gcs()
    key = "../../etc/passwd"

    with pytest.raises(ValueError, match="invalid storage key"):
        if operation == "save":
            await provider.save(key, b"x")
        elif operation == "read":
            await provider.read(key)
        elif operation == "delete":
            await provider.delete(key)
        else:
            await provider.signed_download_url(key, download_filename="x.xlsx")
    assert bucket.objects == {}


async def test_gcs_calls_run_off_the_event_loop_thread() -> None:
    provider, bucket = gcs()
    loop_thread = threading.get_ident()

    await provider.save(export_key(JOB_ID), b"PK")
    await provider.read(export_key(JOB_ID))
    await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")
    await provider.delete(export_key(JOB_ID))

    assert bucket.threads
    assert loop_thread not in bucket.threads


async def test_gcs_signs_a_one_minute_v4_get_url_with_an_attachment_filename() -> None:
    provider, bucket = gcs()
    await provider.save(export_key(JOB_ID), b"PK")
    before = datetime.now(UTC)

    signed = await provider.signed_download_url(
        export_key(JOB_ID), download_filename="ledger_audit_report.xlsx"
    )

    after = datetime.now(UTC)
    assert signed is not None
    url, expires_at = signed
    assert url.startswith(f"https://storage.googleapis.com/{BUCKET}/{JOB_ID}.export.xlsx?")
    [call] = bucket.signed
    assert call["blob"] == f"{JOB_ID}.export.xlsx"
    assert call["version"] == "v4"
    assert call["method"] == "GET"
    assert call["expiration"] == timedelta(seconds=60)
    assert call["response_disposition"] == 'attachment; filename="ledger_audit_report.xlsx"'
    assert expires_at.tzinfo is not None
    assert expires_at.utcoffset() == timedelta(0)
    assert before + timedelta(seconds=60) <= expires_at <= after + timedelta(seconds=60)


async def test_gcs_signed_urls_honour_the_requested_lifetime() -> None:
    provider, bucket = gcs()
    await provider.save(export_key(JOB_ID), b"PK")

    signed = await provider.signed_download_url(
        export_key(JOB_ID), download_filename="a.xlsx", expires_seconds=120
    )

    assert signed is not None
    assert bucket.signed[0]["expiration"] == timedelta(seconds=120)
    assert signed[1] - datetime.now(UTC) <= timedelta(seconds=120)


async def test_gcs_does_not_sign_a_url_for_a_missing_object() -> None:
    provider, bucket = gcs()

    with pytest.raises(FileNotFoundError):
        await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")
    assert bucket.signed == []


async def test_gcs_signing_never_downloads_the_object(monkeypatch: pytest.MonkeyPatch) -> None:
    provider, _ = gcs()
    await provider.save(export_key(JOB_ID), b"PK")

    def no_download(self: FakeBlob) -> bytes:
        raise AssertionError("signing must not pull the workbook into memory")

    monkeypatch.setattr(FakeBlob, "download_as_bytes", no_download)

    assert await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")


async def test_without_a_private_key_urls_are_signed_through_the_iam_api() -> None:
    credentials = MetadataServerCredentials()
    provider, bucket = gcs(credentials)
    await provider.save(export_key(JOB_ID), b"PK")

    await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")

    [call] = bucket.signed
    assert credentials.refreshes == 1
    assert call["service_account_email"] == RUNNER_EMAIL
    assert call["access_token"] == "ya29.metadata-server-token"


async def test_valid_metadata_server_credentials_are_not_refreshed_again() -> None:
    credentials = MetadataServerCredentials()
    credentials.refresh(None)
    provider, bucket = gcs(credentials)
    await provider.save(export_key(JOB_ID), b"PK")

    await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")

    assert credentials.refreshes == 1
    assert bucket.signed[0]["access_token"] == "ya29.metadata-server-token"


async def test_key_file_credentials_sign_locally() -> None:
    provider, bucket = gcs(KeyFileCredentials())
    await provider.save(export_key(JOB_ID), b"PK")

    await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")

    [call] = bucket.signed
    assert "access_token" not in call
    assert "service_account_email" not in call


def test_a_gcs_provider_needs_a_bucket_name() -> None:
    with pytest.raises(ValueError, match="GCS_UPLOAD_BUCKET"):
        GCSStorageProvider("", client=FakeStorageClient(), credentials=KeyFileCredentials())


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_envs_store_objects_in_the_configured_bucket(env: str) -> None:
    settings = _settings(ENV=env, GCS_UPLOAD_BUCKET=BUCKET)

    provider = get_storage_provider(settings)

    assert isinstance(provider, GCSStorageProvider)
    assert provider.bucket_name == BUCKET
    # One provider (and one GCS client) per bucket, not one per request.
    assert get_storage_provider(settings) is provider


def test_the_gcs_client_is_created_lazily() -> None:
    # Building the provider must not look up Application Default Credentials.
    provider = get_storage_provider(_settings(ENV="production", GCS_UPLOAD_BUCKET="lazy-bucket"))

    assert isinstance(provider, GCSStorageProvider)


# --- TaskDispatcher ----------------------------------------------------------------------------


class FakeTasksClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.requests: list[dict[str, Any]] = []
        self.threads: list[int] = []
        self.error = error

    def create_task(self, request: dict[str, Any]) -> object:
        self.threads.append(threading.get_ident())
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return object()


def cloud_dispatcher(client: FakeTasksClient, handler_url: str = HANDLER_URL, **kwargs: Any) -> Any:
    return CloudTasksDispatcher(
        queue_path=QUEUE_PATH,
        handler_url=handler_url,
        service_account_email=INVOKER_EMAIL,
        audience=AUDIENCE,
        client=client,
        **kwargs,
    )


async def test_the_local_dispatcher_runs_the_audit_as_a_background_task() -> None:
    background_tasks = BackgroundTasks()

    await LocalTaskDispatcher().dispatch_audit_job(JOB_ID, background_tasks)

    [task] = background_tasks.tasks
    assert task.func is audit_service.process_audit_job
    assert task.args == (JOB_ID,)


async def test_the_local_dispatcher_resolves_the_worker_at_dispatch_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def patched(job_id: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(audit_service, "process_audit_job", patched)
    background_tasks = BackgroundTasks()

    await LocalTaskDispatcher().dispatch_audit_job(JOB_ID, background_tasks)

    assert background_tasks.tasks[0].func is patched


async def test_the_cloud_dispatcher_enqueues_an_oidc_http_task_for_the_worker_endpoint() -> None:
    client = FakeTasksClient()
    background_tasks = BackgroundTasks()

    await cloud_dispatcher(client).dispatch_audit_job(JOB_ID, background_tasks)

    assert client.requests == [
        {
            "parent": QUEUE_PATH,
            "task": {
                "name": f"{QUEUE_PATH}/tasks/audit-job-{JOB_ID}",
                "dispatch_deadline": {"seconds": 600},
                "http_request": {
                    "http_method": "POST",
                    "url": f"{HANDLER_URL}/api/v1/internal/tasks/audit-jobs/{JOB_ID}",
                    "oidc_token": {
                        "service_account_email": INVOKER_EMAIL,
                        "audience": AUDIENCE,
                    },
                },
            },
        }
    ]
    assert background_tasks.tasks == []


async def test_the_cloud_dispatcher_tolerates_a_trailing_slash_on_the_handler_url() -> None:
    client = FakeTasksClient()

    await cloud_dispatcher(client, f"{HANDLER_URL}/").dispatch_audit_job(JOB_ID, BackgroundTasks())

    url = client.requests[0]["task"]["http_request"]["url"]
    assert url == f"{HANDLER_URL}/api/v1/internal/tasks/audit-jobs/{JOB_ID}"


async def test_the_cloud_dispatcher_calls_cloud_tasks_off_the_event_loop_thread() -> None:
    client = FakeTasksClient()

    await cloud_dispatcher(client).dispatch_audit_job(JOB_ID, BackgroundTasks())

    assert client.threads and client.threads[0] != threading.get_ident()


@pytest.mark.parametrize(
    "missing", ["queue_path", "handler_url", "service_account_email", "audience"]
)
def test_the_cloud_dispatcher_needs_its_whole_configuration(missing: str) -> None:
    values: dict[str, Any] = {
        "queue_path": QUEUE_PATH,
        "handler_url": HANDLER_URL,
        "service_account_email": INVOKER_EMAIL,
        "audience": AUDIENCE,
        missing: "",
    }

    with pytest.raises(ValueError, match=missing.upper()):
        CloudTasksDispatcher(**values, client=FakeTasksClient())


def cloud_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "ENV": "production",
        "CLOUD_TASKS_QUEUE_PATH": QUEUE_PATH,
        "CLOUD_TASKS_HANDLER_URL": HANDLER_URL,
        "CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL": INVOKER_EMAIL,
        "CLOUD_TASKS_OIDC_AUDIENCE": AUDIENCE,
        **overrides,
    }
    return _settings(**values)


def test_local_env_dispatches_with_background_tasks() -> None:
    dispatcher = get_task_dispatcher(cloud_settings(ENV="local"))

    assert isinstance(dispatcher, LocalTaskDispatcher)
    assert isinstance(dispatcher, TaskDispatcher)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_envs_with_a_queue_dispatch_through_cloud_tasks(env: str) -> None:
    settings = cloud_settings(ENV=env)

    dispatcher = get_task_dispatcher(settings)

    assert isinstance(dispatcher, CloudTasksDispatcher)
    assert isinstance(dispatcher, TaskDispatcher)
    # One dispatcher (and one Cloud Tasks client) per configuration, not one per request.
    assert get_task_dispatcher(settings) is dispatcher


def test_a_deployed_env_without_a_queue_falls_back_to_background_tasks() -> None:
    dispatcher = get_task_dispatcher(cloud_settings(CLOUD_TASKS_QUEUE_PATH=""))

    assert isinstance(dispatcher, LocalTaskDispatcher)


def test_a_queue_without_the_rest_of_the_configuration_is_an_error() -> None:
    with pytest.raises(ValueError, match="CLOUD_TASKS_HANDLER_URL"):
        get_task_dispatcher(cloud_settings(CLOUD_TASKS_HANDLER_URL=""))


# --- verify_cloud_tasks_oidc_token -----------------------------------------------------------


VALID_CLAIMS: dict[str, Any] = {
    "iss": "https://accounts.google.com",
    "aud": AUDIENCE,
    "email": INVOKER_EMAIL,
    "email_verified": True,
    "sub": "112233445566778899000",
}


@pytest.fixture
def oidc_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", INVOKER_EMAIL)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeVerifier:
    def __init__(self, claims: dict[str, Any] | None = None, error: Exception | None = None):
        self.claims = claims if claims is not None else dict(VALID_CLAIMS)
        self.error = error
        self.calls: list[tuple[str, object, str | None]] = []
        self.threads: list[int] = []

    def __call__(self, token: str, request: object, audience: str | None = None) -> Any:
        self.calls.append((token, request, audience))
        self.threads.append(threading.get_ident())
        if self.error is not None:
            raise self.error
        return self.claims


def install(monkeypatch: pytest.MonkeyPatch, verifier: FakeVerifier) -> FakeVerifier:
    monkeypatch.setattr(id_token, "verify_oauth2_token", verifier)
    return verifier


def bearer(token: str = "oidc.token.value") -> HTTPAuthorizationCredentials:  # noqa: S107
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def assert_rejected(excinfo: pytest.ExceptionInfo[AppError]) -> None:
    assert excinfo.value.status_code == 401
    assert excinfo.value.error_code == "AUTH_TOKEN_INVALID"
    assert excinfo.value.headers == {"WWW-Authenticate": "Bearer"}


@pytest.mark.usefixtures("oidc_settings")
async def test_a_valid_cloud_tasks_token_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = install(monkeypatch, FakeVerifier())

    claims = await verify_cloud_tasks_oidc_token(bearer("good.oidc.token"))

    assert claims["email"] == INVOKER_EMAIL
    [(token, request, audience)] = verifier.calls
    assert (token, audience) == ("good.oidc.token", AUDIENCE)
    assert request is not None
    # The check may fetch Google's certificates; it must not block the event loop.
    assert verifier.threads[0] != threading.get_ident()


@pytest.mark.usefixtures("oidc_settings")
async def test_a_missing_bearer_token_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = install(monkeypatch, FakeVerifier())

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(None)

    assert_rejected(excinfo)
    assert verifier.calls == []


@pytest.mark.usefixtures("oidc_settings")
@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ValueError("Token has wrong audience"), id="wrong-audience"),
        pytest.param(ValueError("Token expired"), id="expired"),
        pytest.param(ValueError("Wrong issuer"), id="wrong-issuer"),
        pytest.param(
            google_auth_exceptions.InvalidValue("bad signature"),  # type: ignore[no-untyped-call]
            id="bad-signature",
        ),
        pytest.param(
            google_auth_exceptions.TransportError(  # type: ignore[no-untyped-call]
                "certificates unavailable"
            ),
            id="no-certs",
        ),
    ],
)
async def test_a_token_google_does_not_verify_is_rejected(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, FakeVerifier(error=error))

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(bearer())

    assert_rejected(excinfo)


@pytest.mark.usefixtures("oidc_settings")
@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({**VALID_CLAIMS, "email": RUNNER_EMAIL}, id="another-service-account"),
        pytest.param({**VALID_CLAIMS, "email": INVOKER_EMAIL.upper()}, id="email-case"),
        pytest.param({k: v for k, v in VALID_CLAIMS.items() if k != "email"}, id="no-email"),
        pytest.param({**VALID_CLAIMS, "email_verified": False}, id="unverified-email"),
        pytest.param({**VALID_CLAIMS, "email_verified": "true"}, id="string-verified"),
        pytest.param(
            {k: v for k, v in VALID_CLAIMS.items() if k != "email_verified"}, id="no-verified"
        ),
    ],
)
async def test_a_token_for_another_identity_is_rejected(
    claims: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, FakeVerifier(claims))

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(bearer())

    assert_rejected(excinfo)


@pytest.mark.parametrize(
    ("audience", "email"),
    [("", INVOKER_EMAIL), (AUDIENCE, ""), ("", "")],
    ids=["no-audience", "no-service-account", "neither"],
)
async def test_without_the_oidc_configuration_every_token_is_rejected(
    audience: str, email: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", audience)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", email)
    get_settings.cache_clear()
    # Google would accept the token; an unconfigured endpoint must still refuse it.
    verifier = install(monkeypatch, FakeVerifier({**VALID_CLAIMS, "email": email}))

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(bearer())

    assert_rejected(excinfo)
    assert verifier.calls == []


# --- Phase 5 review: GCS errors surface as OSError, signing identity, filename check -------------


async def test_every_gcs_call_gives_up_long_before_the_page_does() -> None:
    provider, bucket = gcs()
    key = export_key(JOB_ID)

    await provider.save(key, b"PK")
    await provider.read(key)
    await provider.signed_download_url(key, download_filename="a.xlsx")
    await provider.delete(key)

    # By default the client insists for 120 s, which is as long as the page waits. The first of
    # the two limits covers sending the whole body: at 10 s it cut a slow upload of 25 MB.
    assert {
        operation: (limits["timeout"], limits["retry"].timeout)
        for operation, limits in bucket.limits.items()
    } == dict.fromkeys(("upload", "download", "exists", "delete"), ((30, 10), 20))


@pytest.mark.parametrize("error", [InvalidResponse(None, "no header"), DataCorruption(None)])
async def test_an_answer_that_the_client_rejects_is_an_os_error(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    # Neither is a `GoogleAPIError`: a malformed answer, and a checksum that does not match.
    def rejected(self: FakeBlob, **limits: Any) -> bytes:
        raise error

    monkeypatch.setattr(FakeBlob, "download_as_bytes", rejected)
    provider, _ = gcs()

    with pytest.raises(OSError, match="GCS"):
        await provider.read(export_key(JOB_ID))


async def test_a_signature_that_never_comes_is_an_os_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The client's call to IAM signBlob takes no limits from us, and has 120 s of its own.
    provider, _ = gcs()
    key = export_key(JOB_ID)
    await provider.save(key, b"PK")
    given_up = threading.Event()

    def silent(self: FakeBlob, **kwargs: Any) -> str:
        given_up.wait(5)
        return "https://storage.googleapis.com/too-late"

    monkeypatch.setattr(FakeBlob, "generate_signed_url", silent)
    monkeypatch.setattr(storage_service, "_SIGNING_TIMEOUT_SECONDS", 0.05)
    try:
        with pytest.raises(OSError):
            await provider.signed_download_url(key, download_filename="a.xlsx")
    finally:
        given_up.set()


async def test_a_gcs_api_error_on_save_is_an_os_error(monkeypatch: pytest.MonkeyPatch) -> None:
    provider, _ = gcs()

    def unavailable(self: FakeBlob, data: bytes, **kwargs: Any) -> None:
        raise ServiceUnavailable("GCS is unavailable")  # type: ignore[no-untyped-call]

    monkeypatch.setattr(FakeBlob, "upload_from_string", unavailable)

    with pytest.raises(OSError, match="GCS is unavailable") as excinfo:
        await provider.save(export_key(JOB_ID), b"PK")
    assert not isinstance(excinfo.value, FileNotFoundError)


async def test_a_refused_signature_is_an_os_error(monkeypatch: pytest.MonkeyPatch) -> None:
    provider, _ = gcs()
    await provider.save(export_key(JOB_ID), b"PK")

    def refused(self: FakeBlob, **kwargs: Any) -> str:
        raise google_auth_exceptions.TransportError(  # type: ignore[no-untyped-call]
            "403 iam.serviceAccounts.signBlob denied"
        )

    monkeypatch.setattr(FakeBlob, "generate_signed_url", refused)

    with pytest.raises(OSError, match="signBlob") as excinfo:
        await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")
    assert not isinstance(excinfo.value, FileNotFoundError)


class UserCredentials:
    """`gcloud auth application-default login`: neither a key nor a service account."""

    valid = True
    token = "ya29.user-token"


async def test_user_credentials_cannot_sign_and_say_why() -> None:
    provider, bucket = gcs(UserCredentials())
    await provider.save(export_key(JOB_ID), b"PK")

    with pytest.raises(OSError, match="service account"):
        await provider.signed_download_url(export_key(JOB_ID), download_filename="a.xlsx")
    assert bucket.signed == []


@pytest.mark.parametrize(
    "filename",
    ['ledger".xlsx', "ledger\\.xlsx", "ledger\r\nX-Injected: 1.xlsx", "ledger\x00.xlsx", ""],
)
async def test_a_download_filename_that_would_break_the_header_is_refused(filename: str) -> None:
    provider, bucket = gcs()
    await provider.save(export_key(JOB_ID), b"PK")

    with pytest.raises(ValueError, match="download filename"):
        await provider.signed_download_url(export_key(JOB_ID), download_filename=filename)
    assert bucket.signed == []


# --- Feature 004 Phase 4 / US2 (T015): batch payload keys and batch evaluation dispatch ----------
# New names are reached through their modules, so this section fails on its own (Red) without
# breaking the collection of the tests above.

BATCH_ID = uuid.UUID("0d9e8f7a-6b5c-4d3e-9f2a-1b0c9d8e7f6a")
BATCH_KEY = f"{BATCH_ID}.batch.json"
BATCH_PAYLOAD = b'{"batch_name": "October card settlements", "transactions": []}'


def test_the_batch_key_is_derived_from_the_batch_id_only() -> None:
    assert storage_service.batch_key(BATCH_ID) == BATCH_KEY


def test_a_batch_key_is_a_valid_storage_key(tmp_path: Path) -> None:
    assert LocalStorageProvider(tmp_path).path_for(BATCH_KEY).name == BATCH_KEY


@pytest.mark.parametrize(
    "key",
    [
        f"{BATCH_ID}.json",
        f"{BATCH_ID}.batch.jsonl",
        f"{BATCH_ID}.BATCH.json",
        f"{BATCH_ID}.batch.json.tmp",
        f"{BATCH_ID}.export.json",
        f"../{BATCH_ID}.batch.json",
        "batch.json",
    ],
)
def test_other_batch_like_keys_are_rejected(key: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid storage key"):
        LocalStorageProvider(tmp_path).path_for(key)


def test_a_batch_payload_has_the_json_media_type() -> None:
    assert storage_service._media_type(BATCH_KEY) == "application/json"


def stored_names(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir())


async def test_local_storage_round_trips_a_batch_payload(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)

    await storage.save(BATCH_KEY, BATCH_PAYLOAD)

    assert stored_names(tmp_path) == [BATCH_KEY]
    assert await storage.read(BATCH_KEY) == BATCH_PAYLOAD

    await storage.delete(BATCH_KEY)

    assert stored_names(tmp_path) == []
    with pytest.raises(FileNotFoundError):
        await storage.read(BATCH_KEY)


async def test_gcs_round_trips_a_batch_payload_as_json() -> None:
    provider, bucket = gcs()

    await provider.save(BATCH_KEY, BATCH_PAYLOAD)

    assert bucket.objects == {BATCH_KEY: BATCH_PAYLOAD}
    assert bucket.content_types[BATCH_KEY] == "application/json"
    assert await provider.read(BATCH_KEY) == BATCH_PAYLOAD

    await provider.delete(BATCH_KEY)

    assert bucket.objects == {}
    with pytest.raises(FileNotFoundError):
        await provider.read(BATCH_KEY)


def test_the_batch_task_path_is_the_internal_worker_route() -> None:
    assert (
        task_dispatcher.BATCH_TASK_PATH_TEMPLATE
        == "/api/v1/internal/tasks/batch-evaluations/{batch_id}"
    )


async def test_the_local_dispatcher_runs_the_batch_evaluation_as_a_background_task() -> None:
    from app.services import batch_anomaly_service

    background_tasks = BackgroundTasks()

    await LocalTaskDispatcher().dispatch_batch_evaluation(BATCH_ID, background_tasks)

    [task] = background_tasks.tasks
    assert task.func is batch_anomaly_service.process_batch_evaluation
    assert task.args == (BATCH_ID,)
    assert task.kwargs == {}


async def test_the_local_dispatcher_resolves_the_batch_worker_at_dispatch_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import batch_anomaly_service

    async def patched(batch_id: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(batch_anomaly_service, "process_batch_evaluation", patched)
    background_tasks = BackgroundTasks()

    await LocalTaskDispatcher().dispatch_batch_evaluation(BATCH_ID, background_tasks)

    assert background_tasks.tasks[0].func is patched


async def test_the_cloud_dispatcher_enqueues_an_oidc_http_task_for_the_batch_worker() -> None:
    client = FakeTasksClient()
    background_tasks = BackgroundTasks()

    await cloud_dispatcher(client).dispatch_batch_evaluation(BATCH_ID, background_tasks)

    assert client.requests == [
        {
            "parent": QUEUE_PATH,
            "task": {
                "name": f"{QUEUE_PATH}/tasks/batch-eval-{BATCH_ID}",
                "dispatch_deadline": {"seconds": 600},
                "http_request": {
                    "http_method": "POST",
                    "url": f"{HANDLER_URL}/api/v1/internal/tasks/batch-evaluations/{BATCH_ID}",
                    "oidc_token": {
                        "service_account_email": INVOKER_EMAIL,
                        "audience": AUDIENCE,
                    },
                },
            },
        }
    ]
    assert background_tasks.tasks == []


async def test_the_cloud_batch_dispatch_tolerates_a_trailing_slash_on_the_handler_url() -> None:
    client = FakeTasksClient()

    await cloud_dispatcher(client, f"{HANDLER_URL}/").dispatch_batch_evaluation(
        BATCH_ID, BackgroundTasks()
    )

    url = client.requests[0]["task"]["http_request"]["url"]
    assert url == f"{HANDLER_URL}/api/v1/internal/tasks/batch-evaluations/{BATCH_ID}"


async def test_the_cloud_batch_dispatch_calls_cloud_tasks_off_the_event_loop_thread() -> None:
    client = FakeTasksClient()

    await cloud_dispatcher(client).dispatch_batch_evaluation(BATCH_ID, BackgroundTasks())

    assert client.threads and client.threads[0] != threading.get_ident()


async def test_audit_and_batch_tasks_target_different_worker_routes() -> None:
    client = FakeTasksClient()
    dispatcher = cloud_dispatcher(client)

    await dispatcher.dispatch_audit_job(BATCH_ID, BackgroundTasks())
    await dispatcher.dispatch_batch_evaluation(BATCH_ID, BackgroundTasks())

    urls = [request["task"]["http_request"]["url"] for request in client.requests]
    assert urls == [
        f"{HANDLER_URL}/api/v1/internal/tasks/audit-jobs/{BATCH_ID}",
        f"{HANDLER_URL}/api/v1/internal/tasks/batch-evaluations/{BATCH_ID}",
    ]


def test_a_dispatcher_without_batch_dispatch_is_not_a_task_dispatcher() -> None:
    class AuditOnlyDispatcher:
        async def dispatch_audit_job(
            self, job_id: uuid.UUID, background_tasks: BackgroundTasks
        ) -> None:
            return None

    assert not isinstance(AuditOnlyDispatcher(), TaskDispatcher)


# --- Feature 005 (T017): the real Cloud Tasks request message -----------------------------------


async def test_real_create_task_request_protobuf_for_audit_and_batch() -> None:
    """The dispatcher's plain-dict requests build real `CreateTaskRequest` messages.

    proto-plus refuses an unknown field or a wrong enum name, so a typo in the dict (which the
    fake client accepts) fails here. Skipped where gRPC cannot be imported.
    """
    tasks_v2 = pytest.importorskip("google.cloud.tasks_v2")
    client = FakeTasksClient()
    dispatcher = cloud_dispatcher(client)

    await dispatcher.dispatch_audit_job(JOB_ID, BackgroundTasks())
    await dispatcher.dispatch_batch_evaluation(BATCH_ID, BackgroundTasks())

    expected_paths = [
        f"/api/v1/internal/tasks/audit-jobs/{JOB_ID}",
        f"/api/v1/internal/tasks/batch-evaluations/{BATCH_ID}",
    ]
    assert len(client.requests) == len(expected_paths)
    for payload, path in zip(client.requests, expected_paths, strict=True):
        request = tasks_v2.CreateTaskRequest(payload)
        http_request = request.task.http_request
        assert request.parent == QUEUE_PATH
        assert http_request.http_method == tasks_v2.HttpMethod.POST
        assert http_request.url == HANDLER_URL + path
        assert http_request.oidc_token.service_account_email == INVOKER_EMAIL
        assert http_request.oidc_token.audience == AUDIENCE
        assert http_request.body == b""  # the id travels in the path; the body is empty
        # Feature 006: a deterministic name and an explicit dispatch deadline.
        assert request.task.dispatch_deadline == timedelta(seconds=600)
    assert [tasks_v2.CreateTaskRequest(payload).task.name for payload in client.requests] == [
        f"{QUEUE_PATH}/tasks/audit-job-{JOB_ID}",
        f"{QUEUE_PATH}/tasks/batch-eval-{BATCH_ID}",
    ]


# --- Feature 006 (US3): Google's OIDC certificates are cached, with one retry on rotation -------

CERTS_URL = "https://www.googleapis.com/oauth2/v1/certs"


class FakeCertsResponse:
    def __init__(self, keys: dict[str, str], *, status: int = 200, **headers: str) -> None:
        self.status = status
        self.headers = {name.replace("_", "-"): value for name, value in headers.items()}
        self.data = json.dumps(keys).encode()


class FakeCertsTransport:
    """Google's certificate endpoint: answers each GET with the next queued response."""

    def __init__(self, *responses: FakeCertsResponse) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def __call__(self, url: str, method: str = "GET", **kwargs: Any) -> FakeCertsResponse:
        self.calls.append((url, method))
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def cached_certs(
    *responses: FakeCertsResponse,
) -> tuple[_CachedCertsRequest, FakeCertsTransport, FakeClock]:
    transport, clock = FakeCertsTransport(*responses), FakeClock()
    return _CachedCertsRequest(transport, clock=clock), transport, clock


def certs(
    keys: dict[str, str] | None = None, *, status: int = 200, max_age: str | None = "300"
) -> FakeCertsResponse:
    headers = {} if max_age is None else {"Cache_Control": f"public, max-age={max_age}"}
    return FakeCertsResponse(keys or {"k1": "cert-1"}, status=status, **headers)


def test_the_module_verifies_through_a_certificate_cache() -> None:
    assert isinstance(task_dispatcher._CERTS_REQUEST, _CachedCertsRequest)


def test_repeated_certificate_fetches_within_max_age_reach_google_once() -> None:
    request, transport, clock = cached_certs(certs(max_age="300"))

    first = request(CERTS_URL, method="GET")
    clock.now += 299
    second = request(CERTS_URL, method="GET")

    assert first is second
    assert transport.calls == [(CERTS_URL, "GET")]


def test_an_expired_certificate_response_is_fetched_again() -> None:
    request, transport, clock = cached_certs(certs(max_age="300"))

    request(CERTS_URL, method="GET")
    clock.now += 300
    request(CERTS_URL, method="GET")

    assert len(transport.calls) == 2


@pytest.mark.parametrize(
    ("max_age", "ttl"),
    [
        pytest.param("5", 60.0, id="clamped-up-to-60"),
        pytest.param("86400", 3600.0, id="clamped-down-to-3600"),
        pytest.param("1200", 1200.0, id="within-bounds"),
        pytest.param(None, 300.0, id="absent-defaults-to-300"),
        pytest.param("soon", 300.0, id="unparseable-defaults-to-300"),
    ],
)
def test_the_cache_lifetime_is_max_age_clamped_to_60_and_3600_seconds(
    max_age: str | None, ttl: float
) -> None:
    request, transport, clock = cached_certs(certs(max_age=max_age))

    request(CERTS_URL, method="GET")
    clock.now += ttl - 1
    request(CERTS_URL, method="GET")
    assert len(transport.calls) == 1
    clock.now += 1
    request(CERTS_URL, method="GET")
    assert len(transport.calls) == 2


def test_the_cache_control_header_is_read_case_insensitively() -> None:
    response = FakeCertsResponse({"k1": "cert-1"}, cache_control="max-age=1200")
    request, transport, clock = cached_certs(response)

    request(CERTS_URL, method="GET")
    clock.now += 1199
    request(CERTS_URL, method="GET")

    assert len(transport.calls) == 1


def test_a_failed_certificate_fetch_is_not_cached() -> None:
    request, transport, _ = cached_certs(certs(status=503), certs())

    assert request(CERTS_URL, method="GET").status == 503
    assert request(CERTS_URL, method="GET").status == 200
    assert len(transport.calls) == 2


def test_only_get_requests_are_cached() -> None:
    request, transport, _ = cached_certs(certs())

    request(CERTS_URL, method="POST")
    request(CERTS_URL, method="POST")

    assert transport.calls == [(CERTS_URL, "POST"), (CERTS_URL, "POST")]


def test_invalidating_the_cache_forces_a_fresh_fetch() -> None:
    request, transport, _ = cached_certs(certs())

    request(CERTS_URL, method="GET")
    request.invalidate()
    request(CERTS_URL, method="GET")

    assert len(transport.calls) == 2


def test_concurrent_fetches_of_a_cached_response_reach_google_once() -> None:
    request, transport, _ = cached_certs(certs())
    request(CERTS_URL, method="GET")
    results: list[Any] = []

    workers = [
        threading.Thread(target=lambda: results.append(request(CERTS_URL, method="GET")))
        for _ in range(16)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert len(results) == 16
    assert len({id(result) for result in results}) == 1
    assert len(transport.calls) == 1


def test_simultaneous_invalidations_clear_the_cache_once() -> None:
    request, _, _ = cached_certs(certs())
    start = threading.Barrier(16)
    cleared: list[bool] = []

    def invalidate() -> None:
        start.wait()
        cleared.append(request.invalidate())

    workers = [threading.Thread(target=invalidate) for _ in range(16)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert sorted(cleared) == [False] * 15 + [True]


class KeyIdVerifier:
    """`verify_oauth2_token` reduced to its certificate check: the token names its key id."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, token: str, request: Any, audience: str | None = None) -> Any:
        self.calls += 1
        keys = json.loads(request(CERTS_URL, method="GET").data)
        if token not in keys:
            raise ValueError(f"Certificate for key id {token} not found.")
        return dict(VALID_CLAIMS)


def install_certs(
    monkeypatch: pytest.MonkeyPatch, *responses: FakeCertsResponse
) -> tuple[FakeCertsTransport, KeyIdVerifier, FakeClock]:
    request, transport, clock = cached_certs(*responses)
    monkeypatch.setattr(task_dispatcher, "_CERTS_REQUEST", request)
    verifier = KeyIdVerifier()
    monkeypatch.setattr(id_token, "verify_oauth2_token", verifier)
    return transport, verifier, clock


@pytest.mark.usefixtures("oidc_settings")
async def test_verifications_within_max_age_fetch_the_certificates_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, verifier, _ = install_certs(monkeypatch, certs({"k1": "cert-1"}))

    for _ in range(3):
        await verify_cloud_tasks_oidc_token(bearer("k1"))

    assert (verifier.calls, len(transport.calls)) == (3, 1)


@pytest.mark.usefixtures("oidc_settings")
async def test_a_rotated_key_refetches_the_certificates_once_and_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, verifier, _ = install_certs(
        monkeypatch, certs({"k1": "cert-1"}), certs({"k1": "cert-1", "k2": "cert-2"})
    )
    await verify_cloud_tasks_oidc_token(bearer("k1"))

    claims = await verify_cloud_tasks_oidc_token(bearer("k2"))

    assert claims["email"] == INVOKER_EMAIL
    # k1 (fetch), then k2: refused on the cached keys, invalidated, accepted on a fresh fetch.
    assert (verifier.calls, len(transport.calls)) == (3, 2)


@pytest.mark.usefixtures("oidc_settings")
async def test_a_token_refused_on_fresh_certificates_too_is_rejected_after_one_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, verifier, _ = install_certs(monkeypatch, certs({"k1": "cert-1"}))
    await verify_cloud_tasks_oidc_token(bearer("k1"))

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(bearer("forged"))

    assert_rejected(excinfo)
    assert (verifier.calls, len(transport.calls)) == (3, 2)


@pytest.mark.usefixtures("oidc_settings")
async def test_a_token_refused_on_freshly_fetched_certificates_is_not_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, verifier, _ = install_certs(monkeypatch, certs({"k1": "cert-1"}))

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(bearer("forged"))

    assert_rejected(excinfo)
    assert (verifier.calls, len(transport.calls)) == (1, 1)


@pytest.mark.usefixtures("oidc_settings")
async def test_a_flood_of_forged_tokens_forces_one_certificate_fetch_per_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Anyone can post a well-formed token; each must not cost a blocking request to Google.
    transport, _, clock = install_certs(monkeypatch, certs({"k1": "cert-1"}))
    await verify_cloud_tasks_oidc_token(bearer("k1"))

    async def fetches_after_a_flood() -> int:
        for _ in range(20):
            with pytest.raises(AppError) as excinfo:
                await verify_cloud_tasks_oidc_token(bearer("forged"))
            assert_rejected(excinfo)
        return len(transport.calls)

    assert await fetches_after_a_flood() == 2
    clock.now += 59.9
    assert await fetches_after_a_flood() == 2
    clock.now += 0.1
    assert await fetches_after_a_flood() == 3

    await verify_cloud_tasks_oidc_token(bearer("k1"))
    assert len(transport.calls) == 3


@pytest.mark.usefixtures("oidc_settings")
async def test_a_key_rotated_during_the_cooldown_is_accepted_once_it_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old, both = certs({"k1": "cert-1"}), certs({"k1": "cert-1", "k2": "cert-2"})
    transport, _, clock = install_certs(monkeypatch, old, old, both)
    await verify_cloud_tasks_oidc_token(bearer("k1"))
    with pytest.raises(AppError):
        await verify_cloud_tasks_oidc_token(bearer("forged"))

    with pytest.raises(AppError) as excinfo:
        await verify_cloud_tasks_oidc_token(bearer("k2"))
    clock.now += 60
    claims = await verify_cloud_tasks_oidc_token(bearer("k2"))

    assert_rejected(excinfo)
    assert claims["email"] == INVOKER_EMAIL
    assert len(transport.calls) == 3


# --- Feature 006 (US3): deterministic task names, dispatch deadline, idempotent AlreadyExists ---


async def test_the_dispatch_deadline_is_the_configured_one() -> None:
    client = FakeTasksClient()
    dispatcher = cloud_dispatcher(client, dispatch_deadline_seconds=900)

    await dispatcher.dispatch_audit_job(JOB_ID, BackgroundTasks())
    await dispatcher.dispatch_batch_evaluation(BATCH_ID, BackgroundTasks())

    deadlines = [request["task"]["dispatch_deadline"] for request in client.requests]
    assert deadlines == [{"seconds": 900}, {"seconds": 900}]


def test_the_dispatcher_takes_its_deadline_from_the_settings() -> None:
    dispatcher = get_task_dispatcher(cloud_settings(CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS=900))

    assert isinstance(dispatcher, CloudTasksDispatcher)
    assert dispatcher.dispatch_deadline_seconds == 900
    default = get_task_dispatcher(cloud_settings())
    assert isinstance(default, CloudTasksDispatcher)
    assert default.dispatch_deadline_seconds == 600


@pytest.mark.parametrize(
    ("dispatch", "name"),
    [
        pytest.param("dispatch_audit_job", f"audit-job-{JOB_ID}", id="audit"),
        pytest.param("dispatch_batch_evaluation", f"batch-eval-{JOB_ID}", id="batch"),
    ],
)
async def test_a_task_that_already_exists_is_an_idempotent_success(
    dispatch: str, name: str, caplog: pytest.LogCaptureFixture
) -> None:
    client = FakeTasksClient(error=AlreadyExists("Requested entity already exists"))  # type: ignore[no-untyped-call]
    caplog.set_level(logging.INFO, logger=task_dispatcher.__name__)

    await getattr(cloud_dispatcher(client), dispatch)(JOB_ID, BackgroundTasks())

    [record] = [r for r in caplog.records if "already exists" in r.getMessage()]
    assert record.levelno == logging.INFO
    assert f"{QUEUE_PATH}/tasks/{name}" in record.getMessage()


async def test_other_cloud_tasks_errors_still_fail_the_dispatch() -> None:
    client = FakeTasksClient(error=ServiceUnavailable("queue unavailable"))  # type: ignore[no-untyped-call]

    with pytest.raises(ServiceUnavailable):
        await cloud_dispatcher(client).dispatch_audit_job(JOB_ID, BackgroundTasks())
