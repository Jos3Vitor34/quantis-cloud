"""Integration tests for the audit endpoints.

Phase 3 (US1, T015): `POST /api/v1/audits`. Phase 4 (US2, T024): the background audit it starts.
httpx's ASGI transport returns only after background tasks finish, so a job is already audited
when the upload response arrives.
"""

import io
import uuid
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from openpyxl import Workbook
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import Anomaly, AuditJob, User
from app.schemas.audit import AuditMetadataSummary
from app.services import audit_service
from tests.utils import build_app

AUDITS_PATH = "/api/v1/audits"
DEMO_PATH = "/api/v1/auth/demo"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
VALID_CSV = b"invoice_id,vendor,amount\nINV-001,Acme,125.50\nINV-002,Globex,-80.00\n"
CSV_MIME = "text/csv"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def demo_session(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(DEMO_PATH)
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


async def standard_session(client: httpx.AsyncClient) -> dict[str, Any]:
    credentials = {"email": f"analyst-{uuid.uuid4().hex[:8]}@quantis.io", "password": "Audit2026!"}
    assert (await client.post(REGISTER_PATH, json=credentials)).status_code == 201
    response = await client.post(LOGIN_PATH, json=credentials)
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def csv_of_size(size: int) -> bytes:
    """A valid CSV of exactly `size` bytes."""
    header = b"invoice_id,amount\n"
    row = b"INV-000001,125.50\n"
    rows, remainder = divmod(size - len(header), len(row))
    return header + row * rows + b"9" * remainder


def xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["invoice_id", "amount"])
    sheet.append(["INV-001", 125.5])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def post_upload(
    client: httpx.AsyncClient,
    token: str | None,
    filename: str,
    content: bytes,
    mime: str = CSV_MIME,
    key_columns: str | None = None,
) -> httpx.Response:
    data = {} if key_columns is None else {"key_columns": key_columns}
    return await client.post(
        AUDITS_PATH,
        headers={} if token is None else bearer(token),
        files={"file": (filename, content, mime)},
        data=data,
    )


async def count_jobs(db_session: AsyncSession) -> int:
    return await db_session.scalar(select(func.count()).select_from(AuditJob)) or 0


def stored_files(directory: Path) -> list[Path]:
    return sorted(directory.iterdir()) if directory.exists() else []


# --- Accepted uploads --------------------------------------------------------------------------


@pytest.fixture
def paused_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the background audit from running, to inspect a job as the upload left it."""

    async def do_not_process(job_id: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(audit_service, "process_audit_job", do_not_process)


@pytest.mark.parametrize("tier", ["demo", "standard"])
@pytest.mark.parametrize(
    ("filename", "content", "mime", "file_format"),
    [
        pytest.param("ledger.csv", VALID_CSV, CSV_MIME, "CSV", id="csv"),
        pytest.param("ledger.xlsx", xlsx_bytes(), XLSX_MIME, "XLSX", id="xlsx"),
    ],
)
@pytest.mark.usefixtures("paused_worker")
async def test_a_valid_upload_creates_a_pending_job_owned_by_the_user(
    tier: str,
    filename: str,
    content: bytes,
    mime: str,
    file_format: str,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    session = await (demo_session(client) if tier == "demo" else standard_session(client))

    response = await post_upload(client, session["access_token"], filename, content, mime)

    assert response.status_code == 202
    body = response.json()
    assert body["user_id"] == session["user"]["id"]
    assert body["is_sample"] is False
    assert body["filename"] == filename
    assert body["file_format"] == file_format
    assert body["file_size_bytes"] == len(content)
    assert body["status"] == "PENDING"
    assert body["row_count"] is None
    assert body["column_count"] is None
    assert body["anomaly_count"] == 0
    assert body["error_message"] is None
    assert body["completed_at"] is None

    job = await db_session.get(AuditJob, uuid.UUID(body["id"]))
    assert job is not None
    assert str(job.user_id) == session["user"]["id"]
    assert job.status == "PENDING"
    assert job.is_sample is False


@pytest.mark.usefixtures("paused_worker")
async def test_the_upload_is_stored_under_a_server_generated_key(
    client: httpx.AsyncClient, upload_dir: Path
) -> None:
    session = await demo_session(client)

    response = await post_upload(client, session["access_token"], "../../evil.csv", VALID_CSV)

    assert response.status_code == 202
    job_id = response.json()["id"]
    assert response.json()["filename"] == "evil.csv"
    assert stored_files(upload_dir) == [upload_dir / f"{job_id}.csv"]
    assert (upload_dir / f"{job_id}.csv").read_bytes() == VALID_CSV


async def stored_key_columns(db_session: AsyncSession, job_id: str) -> tuple[Any, bool]:
    """The persisted `key_columns` and whether it is SQL NULL (not JSON `null`)."""
    row = (
        await db_session.execute(
            text("SELECT key_columns, key_columns IS NULL FROM audit_jobs WHERE id = :id"),
            {"id": uuid.UUID(job_id)},
        )
    ).one()
    return row[0], row[1]


@pytest.mark.parametrize(
    ("key_columns", "expected"),
    [
        pytest.param("invoice_id,vendor", ["invoice_id", "vendor"], id="plain"),
        pytest.param(" invoice_id , vendor ", ["invoice_id", "vendor"], id="trimmed"),
        pytest.param("invoice_id,, vendor ,", ["invoice_id", "vendor"], id="empty-entries"),
        pytest.param("Invoice ID", ["Invoice ID"], id="inner-space-and-case-kept"),
    ],
)
async def test_key_columns_are_persisted_on_the_job_as_a_trimmed_list(
    key_columns: str,
    expected: list[str],
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.csv", VALID_CSV, key_columns=key_columns
    )

    assert response.status_code == 202
    assert await stored_key_columns(db_session, response.json()["id"]) == (expected, False)


@pytest.mark.parametrize("key_columns", [None, "", "   ", " , ,"])
async def test_omitted_or_blank_key_columns_are_stored_as_null(
    key_columns: str | None, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.csv", VALID_CSV, key_columns=key_columns
    )

    assert response.status_code == 202
    assert await stored_key_columns(db_session, response.json()["id"]) == (None, True)


async def test_a_standard_user_may_upload_more_than_the_demo_cap(
    client: httpx.AsyncClient,
) -> None:
    session = await standard_session(client)
    content = csv_of_size(get_settings().MAX_UPLOAD_BYTES_DEMO + 1)

    response = await post_upload(client, session["access_token"], "ledger.csv", content)

    assert response.status_code == 202
    assert response.json()["file_size_bytes"] == len(content)


# --- Rejected uploads --------------------------------------------------------------------------


async def assert_nothing_stored(db_session: AsyncSession, upload_dir: Path) -> None:
    assert await count_jobs(db_session) == 0
    assert stored_files(upload_dir) == []


async def test_a_demo_upload_over_5_mb_is_too_large(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    session = await demo_session(client)
    content = csv_of_size(5 * 1024 * 1024 + 1)

    response = await post_upload(client, session["access_token"], "ledger.csv", content)

    assert response.status_code == 413
    assert response.json()["error_code"] == "AUDIT_FILE_TOO_LARGE"
    await assert_nothing_stored(db_session, upload_dir)


async def test_a_standard_upload_over_25_mb_is_too_large(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    session = await standard_session(client)
    content = csv_of_size(25 * 1024 * 1024 + 1)

    response = await post_upload(client, session["access_token"], "ledger.csv", content)

    assert response.status_code == 413
    assert response.json()["error_code"] == "AUDIT_FILE_TOO_LARGE"
    await assert_nothing_stored(db_session, upload_dir)


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        pytest.param("invoice.csv", b"MZ\x90\x00\x03\x00\x00\x00\x04\x00", id="exe-as-csv"),
        pytest.param("ledger.csv", b"\x7fELF\x02\x01\x01\x00", id="elf-as-csv"),
        pytest.param("ledger.csv", b"invoice,amount\n\x00\x00\x00\n", id="nul-bytes"),
        pytest.param("ledger.xlsx", VALID_CSV, id="csv-as-xlsx"),
        pytest.param("ledger.xlsx", b"PK\x03\x04garbage", id="corrupted-zip"),
        pytest.param("ledger.pdf", b"%PDF-1.7\n", id="pdf"),
        pytest.param("ledger.csv", b"", id="empty"),
    ],
)
async def test_spoofed_or_invalid_files_are_rejected(
    filename: str,
    content: bytes,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
) -> None:
    session = await demo_session(client)

    response = await post_upload(client, session["access_token"], filename, content)

    assert response.status_code == 422
    assert response.json()["error_code"] == "AUDIT_FILE_INVALID"
    await assert_nothing_stored(db_session, upload_dir)


async def test_key_columns_longer_than_1000_characters_are_a_validation_error(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.csv", VALID_CSV, key_columns="k" * 1001
    )

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"
    assert await count_jobs(db_session) == 0


async def test_an_unauthenticated_upload_is_rejected(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    response = await post_upload(client, None, "ledger.csv", VALID_CSV)

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    await assert_nothing_stored(db_session, upload_dir)


async def test_an_expired_demo_session_cannot_upload(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    started = datetime.now(UTC) - timedelta(minutes=61)
    user = User(
        email=f"demo-{uuid.uuid4()}@demo.quantis.local",
        hashed_password="locked",
        is_demo=True,
        created_at=started,
        updated_at=started,
    )
    db_session.add(user)
    await db_session.flush()
    # A token that has not expired yet, for a user whose demo hour is over.
    token = create_access_token(
        user_id=user.id, email=user.email, is_demo=True, expires_in=timedelta(minutes=15)
    )

    response = await post_upload(client, token, "ledger.csv", VALID_CSV)

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_DEMO_SESSION_EXPIRED"
    await assert_nothing_stored(db_session, upload_dir)


# --- Upload rate limiting ----------------------------------------------------------------------


async def test_the_21st_upload_in_an_hour_is_rate_limited(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)
    for attempt in range(20):
        response = await post_upload(client, session["access_token"], "ledger.csv", VALID_CSV)
        assert response.status_code == 202, attempt

    response = await post_upload(client, session["access_token"], "ledger.csv", VALID_CSV)

    assert response.status_code == 429
    assert response.json()["error_code"] == "AUDIT_RATE_LIMITED"
    assert 0 < int(response.headers["Retry-After"]) <= 3600
    assert await count_jobs(db_session) == 20


async def test_rejected_uploads_count_toward_the_rate_limit(client: httpx.AsyncClient) -> None:
    session = await demo_session(client)
    for _ in range(20):
        response = await post_upload(client, session["access_token"], "x.csv", b"MZ\x90\x00")
        assert response.status_code == 422

    response = await post_upload(client, session["access_token"], "ledger.csv", VALID_CSV)

    assert response.status_code == 429


async def test_the_upload_rate_limit_is_independent_of_the_auth_limits(
    client: httpx.AsyncClient,
) -> None:
    session = await demo_session(client)
    for _ in range(20):
        response = await post_upload(client, session["access_token"], "ledger.csv", VALID_CSV)
        assert response.status_code == 202

    # The demo endpoint keeps its own budget (10/hour); only one call was used above.
    assert (await client.post(DEMO_PATH)).status_code == 200


# --- Body size guard (review fix): refuse before the multipart body is parsed -------------------


@pytest.fixture
async def small_cap_client(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    """An app whose standard cap is 2,000 bytes (so the guard trips at 2,000 + 64 KiB)."""
    monkeypatch.setenv("MAX_UPLOAD_BYTES_STANDARD", "2000")
    monkeypatch.setenv("MAX_UPLOAD_BYTES_DEMO", "1000")
    get_settings.cache_clear()
    app = build_app(db_session)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http_client:
        yield http_client


GUARD_LIMIT = 2000 + 64 * 1024


async def chunks(total: int, size: int = 16 * 1024) -> AsyncIterator[bytes]:
    """A well-formed multipart file part whose content streams on past `total` bytes."""
    yield (
        b'--x\r\nContent-Disposition: form-data; name="file"; filename="ledger.csv"\r\n'
        b"Content-Type: text/csv\r\n\r\n"
    )
    sent = 0
    while sent < total:
        piece = min(size, total - sent)
        sent += piece
        yield b"a" * piece


async def test_a_declared_body_over_the_standard_cap_is_refused_before_authentication(
    small_cap_client: httpx.AsyncClient,
) -> None:
    response = await post_upload(small_cap_client, None, "ledger.csv", b"a" * (GUARD_LIMIT + 1))

    assert response.status_code == 413
    assert response.json() == {
        "detail": "The file exceeds the maximum upload size of 0.00190735 MB.",
        "error_code": "AUDIT_FILE_TOO_LARGE",
    }


async def test_a_streamed_body_without_content_length_is_cut_off_at_the_cap(
    small_cap_client: httpx.AsyncClient,
) -> None:
    response = await small_cap_client.post(
        AUDITS_PATH,
        headers={"Content-Type": "multipart/form-data; boundary=x"},
        content=chunks(GUARD_LIMIT + 1),
    )

    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert response.json()["error_code"] == "AUDIT_FILE_TOO_LARGE"


async def test_bodies_within_the_guard_still_reach_the_endpoint(
    small_cap_client: httpx.AsyncClient,
) -> None:
    session = await demo_session(small_cap_client)

    response = await post_upload(small_cap_client, session["access_token"], "ledger.csv", VALID_CSV)

    assert response.status_code == 202


async def test_the_guard_response_carries_cors_headers_for_the_spa(
    small_cap_client: httpx.AsyncClient,
) -> None:
    response = await small_cap_client.post(
        AUDITS_PATH,
        headers={"Origin": "http://localhost:5173"},
        files={"file": ("ledger.csv", b"a" * (GUARD_LIMIT + 1), CSV_MIME)},
    )

    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_other_routes_are_not_size_guarded(small_cap_client: httpx.AsyncClient) -> None:
    response = await small_cap_client.post(
        LOGIN_PATH,
        json={"email": "analyst@quantis.io", "password": "x" * (GUARD_LIMIT + 1)},
    )

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"


# --- Framework HTTP errors use the ErrorResponse envelope (T022a) -------------------------------


def assert_error_envelope(response: httpx.Response) -> dict[str, Any]:
    body: dict[str, Any] = response.json()
    assert set(body) == {"detail", "error_code"}
    assert isinstance(body["detail"], str)
    assert body["detail"]
    assert body["error_code"] == "VALIDATION_ERROR"
    return body


FILE_PART = b'--quantis\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n'


@pytest.mark.parametrize(
    ("content_type", "content"),
    [
        pytest.param("multipart/form-data", FILE_PART, id="no-boundary"),
        pytest.param(
            "multipart/form-data; boundary=quantis",
            b"--quantis\r\nnot a header\r\n\r\nx\r\n--quantis--\r\n",
            id="bad-part-header",
        ),
        pytest.param(
            "multipart/form-data; boundary=quantis", b"--other\r\n\r\n", id="wrong-boundary"
        ),
    ],
)
async def test_a_malformed_multipart_body_is_a_400_error_response(
    content_type: str,
    content: bytes,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
) -> None:
    session = await demo_session(client)

    response = await client.post(
        AUDITS_PATH,
        headers={**bearer(session["access_token"]), "Content-Type": content_type},
        content=content,
    )

    assert response.status_code == 400
    assert_error_envelope(response)
    await assert_nothing_stored(db_session, upload_dir)


async def test_an_unknown_route_is_a_404_error_response(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert assert_error_envelope(response)["detail"] == "Not Found"


async def test_an_unsupported_method_is_a_405_error_response_that_keeps_allow(
    client: httpx.AsyncClient,
) -> None:
    response = await client.delete(LOGIN_PATH)

    assert response.status_code == 405
    assert assert_error_envelope(response)["detail"] == "Method Not Allowed"
    assert response.headers["allow"] == "POST"


async def test_an_unsupported_method_on_the_upload_route_is_a_405_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.put(AUDITS_PATH)

    assert response.status_code == 405
    assert_error_envelope(response)
    assert "POST" in response.headers["allow"]


# --- Background audit (US2, T024) --------------------------------------------------------------

SAMPLE_LEDGER = Path(__file__).resolve().parents[3] / "sample_data" / "demo_ledger_anomalies.csv"


async def reload_job(db_session: AsyncSession, job_id: str) -> AuditJob:
    """The job as the worker left it (the worker wrote through its own session)."""
    db_session.expire_all()
    job = await db_session.get(AuditJob, uuid.UUID(job_id))
    assert job is not None
    return job


async def job_anomalies(db_session: AsyncSession, job_id: str) -> list[Anomaly]:
    result = await db_session.scalars(
        select(Anomaly).where(Anomaly.audit_job_id == uuid.UUID(job_id))
    )
    return list(result)


async def test_an_upload_is_audited_in_the_background(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    session = await standard_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.csv", SAMPLE_LEDGER.read_bytes()
    )

    assert response.status_code == 202
    assert response.json()["status"] == "PENDING"
    job = await reload_job(db_session, response.json()["id"])
    assert job.status == "COMPLETED"
    assert (job.row_count, job.column_count, job.anomaly_count) == (63, 7, 12)
    assert job.error_message is None
    assert job.completed_at is not None
    summary = AuditMetadataSummary.model_validate(job.metadata_summary)
    assert summary.sheet_name is None
    assert summary.total_detected_anomalies == summary.persisted_anomaly_count == 12
    assert summary.key_columns_used == ["invoice_id", "vendor_code"]
    assert summary.benford_analyses[0].status == "VIOLATION"
    anomalies = await job_anomalies(db_session, response.json()["id"])
    assert len(anomalies) == 12
    [formula] = [a for a in anomalies if a.anomaly_type == "FORMULA_INJECTION"]
    assert (formula.row_index, formula.column_name) == (61, "description")
    assert formula.observed_value == "'=CMD|' /C calc'!A0"
    assert stored_files(upload_dir) == []


async def test_the_audit_uses_the_key_columns_saved_on_the_job(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client,
        session["access_token"],
        "ledger.csv",
        SAMPLE_LEDGER.read_bytes(),
        key_columns=" invoice_id , vendor_code ",
    )

    job = await reload_job(db_session, response.json()["id"])
    assert job.status == "COMPLETED"
    summary = AuditMetadataSummary.model_validate(job.metadata_summary)
    assert summary.key_columns_used == ["invoice_id", "vendor_code"]


async def test_an_xlsx_upload_records_the_audited_sheet(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.xlsx", xlsx_bytes(), XLSX_MIME
    )

    job = await reload_job(db_session, response.json()["id"])
    assert job.status == "COMPLETED"
    assert (job.row_count, job.column_count) == (1, 2)
    assert AuditMetadataSummary.model_validate(job.metadata_summary).sheet_name == "Sheet"
    assert stored_files(upload_dir) == []


def header_only_xlsx() -> bytes:
    workbook = Workbook()
    workbook.active.append(["invoice_id", "amount"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def unreadable_xlsx() -> bytes:
    """Passes the upload's container checks, but is no workbook openpyxl can load."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "not xml")
        archive.writestr("xl/worksheets/sheet1.xml", "not xml either")
    return buffer.getvalue()


async def assert_failed(
    db_session: AsyncSession, upload_dir: Path, job_id: str, message: str
) -> AuditJob:
    job = await reload_job(db_session, job_id)
    assert job.status == "FAILED"
    assert job.error_message == message
    assert job.completed_at is not None
    assert (job.row_count, job.column_count, job.metadata_summary) == (None, None, None)
    assert await job_anomalies(db_session, job_id) == []
    assert stored_files(upload_dir) == []
    return job


@pytest.mark.parametrize(
    ("filename", "content", "mime"),
    [
        pytest.param("ledger.csv", b"invoice_id,amount\n,\n", CSV_MIME, id="csv-blank-row"),
        pytest.param("ledger.xlsx", header_only_xlsx(), XLSX_MIME, id="xlsx-header-only"),
    ],
)
async def test_a_table_without_data_rows_fails(
    filename: str,
    content: bytes,
    mime: str,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
) -> None:
    session = await demo_session(client)

    response = await post_upload(client, session["access_token"], filename, content, mime)

    assert response.status_code == 202
    await assert_failed(
        db_session, upload_dir, response.json()["id"], "The spreadsheet has no data rows."
    )


@pytest.fixture
def small_row_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ROWS_STANDARD", "3")
    monkeypatch.setenv("MAX_ROWS_DEMO", "2")
    get_settings.cache_clear()


@pytest.mark.usefixtures("small_row_limits")
@pytest.mark.parametrize(
    ("tier", "rows", "message"),
    [
        (
            "standard",
            4,
            "Spreadsheet exceeds the maximum allowed row limit of 3 rows for standard accounts.",
        ),
        (
            "demo",
            3,
            "Spreadsheet exceeds the maximum allowed row limit of 2 rows for demo sessions.",
        ),
    ],
)
async def test_a_table_over_the_tier_row_limit_fails(
    tier: str,
    rows: int,
    message: str,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
) -> None:
    session = await (demo_session(client) if tier == "demo" else standard_session(client))
    content = b"invoice_id,amount\n" + b"".join(b"INV-%d,1\n" % i for i in range(rows))

    response = await post_upload(client, session["access_token"], "ledger.csv", content)

    assert response.status_code == 202
    await assert_failed(db_session, upload_dir, response.json()["id"], message)


@pytest.mark.usefixtures("small_row_limits")
async def test_a_table_at_the_tier_row_limit_completes(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.csv", b"invoice_id,amount\nA,1\nB,2\n"
    )

    assert (await reload_job(db_session, response.json()["id"])).status == "COMPLETED"


async def test_an_unreadable_workbook_fails_with_a_user_safe_message(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.xlsx", unreadable_xlsx(), XLSX_MIME
    )

    assert response.status_code == 202
    await assert_failed(
        db_session,
        upload_dir,
        response.json()["id"],
        "The spreadsheet could not be read. Check that it is a valid .csv or .xlsx file.",
    )


# --- Post-Phase 4 rulings (T029a) ---------------------------------------------------------------


@pytest.fixture
def small_column_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_COLUMNS_STANDARD", "3")
    monkeypatch.setenv("MAX_COLUMNS_DEMO", "2")
    get_settings.cache_clear()


@pytest.mark.usefixtures("small_column_limits")
@pytest.mark.parametrize(
    ("tier", "columns", "message"),
    [
        (
            "standard",
            4,
            "Spreadsheet exceeds the maximum allowed column limit of 3 columns for standard "
            "accounts.",
        ),
        (
            "demo",
            3,
            "Spreadsheet exceeds the maximum allowed column limit of 2 columns for demo sessions.",
        ),
    ],
)
async def test_a_table_over_the_tier_column_limit_fails(
    tier: str,
    columns: int,
    message: str,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
) -> None:
    session = await (demo_session(client) if tier == "demo" else standard_session(client))
    header = ",".join(f"c{i}" for i in range(columns)).encode()
    content = header + b"\n" + b",".join(b"1" for _ in range(columns)) + b"\n"

    response = await post_upload(client, session["access_token"], "wide.csv", content)

    assert response.status_code == 202
    await assert_failed(db_session, upload_dir, response.json()["id"], message)


@pytest.mark.usefixtures("small_column_limits")
async def test_a_table_at_the_tier_column_limit_completes(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.csv", b"invoice_id,amount\nA,1\nB,2\n"
    )

    assert (await reload_job(db_session, response.json()["id"])).status == "COMPLETED"


async def test_a_semicolon_separated_upload_is_audited_column_by_column(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await standard_session(client)
    content = b"invoice_id;vendor;amount\nINV-1;Acme;10\nINV-1;Globex;20\n"

    response = await post_upload(client, session["access_token"], "erp-export.csv", content)

    job = await reload_job(db_session, response.json()["id"])
    assert job.status == "COMPLETED"
    assert (job.row_count, job.column_count) == (2, 3)
    summary = AuditMetadataSummary.model_validate(job.metadata_summary)
    assert summary.sanitized_headers == ["invoice_id", "vendor", "amount"]
    assert summary.key_columns_used == ["invoice_id"]


def formula_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["quantity", "price", "total", "link"])
    sheet.append([2, 10, "=A2*B2", "ok"])
    sheet.append([3, 10, "=SUM(A3:B3)", '=HYPERLINK("https://evil.example","Click")'])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def test_an_xlsx_upload_flags_only_dangerous_formulas(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    session = await demo_session(client)

    response = await post_upload(
        client, session["access_token"], "ledger.xlsx", formula_xlsx(), XLSX_MIME
    )

    job = await reload_job(db_session, response.json()["id"])
    assert job.status == "COMPLETED"
    formulas = [
        (a.row_index, a.column_name, a.severity, a.observed_value)
        for a in await job_anomalies(db_session, response.json()["id"])
        if a.anomaly_type == "FORMULA_INJECTION"
    ]
    assert formulas == [
        (2, "link", "CRITICAL", '\'=HYPERLINK("https://evil.example","Click")'),
    ]
