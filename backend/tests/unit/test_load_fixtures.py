"""The load run's input files (`scripts/load_fixtures.py`): repeatable, on the intended side of
every size limit, and with the number of findings the run expects back from the API.
"""

import json
from pathlib import Path

import openpyxl
import pytest
from scripts import load_fixtures

from app.core.config import Settings, get_settings
from app.main import AUDIT_UPLOAD_PATH, BATCH_SUBMIT_PATH, _body_rules
from app.schemas.batch import TransactionBatchCreateRequest
from app.services import statistical_engine
from app.services.batch_anomaly_service import evaluate_batch


@pytest.fixture
def settings() -> Settings:
    return get_settings()


def large_from(settings: Settings, path: str) -> int:
    large = _body_rules(settings)[("POST", path)].large
    assert large is not None
    return large.from_bytes


def test_the_same_seed_gives_the_same_rows_and_another_seed_does_not() -> None:
    assert load_fixtures.ledger_rows(200) == load_fixtures.ledger_rows(200)
    assert load_fixtures.ledger_rows(200) != load_fixtures.ledger_rows(200, seed=1)
    assert load_fixtures.batch(200) == load_fixtures.batch(200)


def test_the_workbook_holds_the_same_rows_as_the_generator(tmp_path: Path) -> None:
    rows = load_fixtures.ledger_rows(300)
    path = tmp_path / "ledger.xlsx"

    load_fixtures.write_xlsx(path, rows)

    sheet = openpyxl.load_workbook(path, read_only=True).worksheets[0]
    stored = [tuple("" if cell is None else cell for cell in row) for row in sheet.values]
    assert stored == [load_fixtures.LEDGER_COLUMNS, *rows]


def test_the_full_workbook_has_the_most_rows_a_standard_user_may_upload(
    settings: Settings,
) -> None:
    assert load_fixtures.FULL_LEDGER_ROWS == settings.MAX_ROWS_STANDARD == 100_000
    assert len(load_fixtures.LEDGER_COLUMNS) == 10


def test_the_large_csv_takes_a_large_body_slot_and_fits_the_demo_tier(
    settings: Settings, tmp_path: Path
) -> None:
    path = tmp_path / "ledger.csv"
    load_fixtures.write_large_csv(path)

    assert large_from(settings, AUDIT_UPLOAD_PATH) * 1.5 < path.stat().st_size
    assert path.stat().st_size < settings.MAX_UPLOAD_BYTES_DEMO
    outcome = statistical_engine.audit_spreadsheet(
        path.read_bytes(),
        "CSV",
        max_rows=settings.MAX_ROWS_DEMO,
        is_demo=True,
        max_columns=settings.MAX_COLUMNS_DEMO,
        key_columns=None,
        max_persisted_anomalies=settings.MAX_PERSISTED_ANOMALIES_PER_JOB,
    )
    assert outcome.total_anomalies == load_fixtures.expected_findings(outcome.row_count)


@pytest.mark.parametrize(
    ("padding", "takes_a_slot"),
    [(0, False), (load_fixtures.LARGE_BATCH_PADDING, True)],
    ids=["ordinary", "large"],
)
def test_a_batch_is_valid_and_on_the_intended_side_of_the_large_body_line(
    padding: int, takes_a_slot: bool, settings: Settings
) -> None:
    body = load_fixtures.batch(1_000, padding=padding)

    size = len(json.dumps(body).encode())
    assert (size > large_from(settings, BATCH_SUBMIT_PATH)) is takes_a_slot
    request = TransactionBatchCreateRequest.model_validate(body)
    assessment = evaluate_batch(
        request.batch_name, request.currency, request.transactions, settings
    )
    assert assessment.anomaly_count == load_fixtures.EXPECTED_FLAGGED


def test_main_writes_every_file_and_what_to_expect_from_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(load_fixtures, "FULL_LEDGER_ROWS", 2_000)

    load_fixtures.main([str(tmp_path)])

    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "batch_1000.json",
        "batch_large.json",
        "expected.json",
        "ledger_100k.xlsx",
        "ledger_2mb.csv",
    ]
    assert json.loads((tmp_path / "expected.json").read_text()) == {
        "ledger_100k.xlsx": 46,
        "ledger_2mb.csv": 112,
        "demo_ledger_anomalies.csv": 12,
        "batch_1000.json": 10,
        "batch_large.json": 10,
    }
