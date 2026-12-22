"""Input files for the load run (`scripts/load_test.py`), always the same for one seed.

The runner pipes this file into `python -` inside the API image, which has openpyxl, so the host
and the CI job need no Python packages. It must therefore import nothing from this repository.

The anomalies are planted, so the number of findings follows from the number of rows: the run
checks that the API, under load, returns exactly that number.
"""

import csv
import json
import random
import sys
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl

SEED = 20261222
FULL_LEDGER_ROWS = 100_000  # MAX_ROWS_STANDARD
LARGE_CSV_ROWS = 5_000
LARGE_CSV_PADDING = 300  # characters per row: about 2 MiB, over the 1 MiB large-body line
LARGE_BATCH_PADDING = 250  # characters per transaction: over the 256 KiB large-body line
SMALL_LEDGER_FINDINGS = 12  # sample_data/demo_ledger_anomalies.csv

LEDGER_COLUMNS = (
    "invoice_id",
    "vendor_code",
    "vendor_name",
    "invoice_date",
    "due_date",
    "cost_center",
    "amount",
    "tax_rate",
    "currency",
    "description",
)
MISSING_EVERY = 50  # rows with no cost center
OUTLIER_EVERY = 1_000  # rows with an extreme amount
BENFORD_COLUMNS = 2  # amount and tax_rate are uniform, so neither follows Benford's Law
FLAGGED_EVERY = 100  # transactions with an extreme amount
EXPECTED_FLAGGED = 10  # in a batch of 1,000

Row = tuple[str | float, ...]


def ledger_rows(rows: int, *, seed: int = SEED, padding: int = 0) -> list[Row]:
    rng = random.Random(seed)  # noqa: S311 - test data, not a secret
    start = date(2026, 1, 5)
    ledger: list[Row] = []
    for i in range(rows):
        vendor = rng.randrange(200)
        issued = start + timedelta(days=rng.randrange(240))
        amount = round(rng.uniform(900, 1_700), 2)
        ledger.append(
            (
                f"INV-{i:06d}",
                f"V-{vendor:04d}",
                f"Vendor {vendor:04d} Trading",
                issued.isoformat(),
                (issued + timedelta(days=30)).isoformat(),
                "" if i % MISSING_EVERY == 25 else f"CC-{rng.randrange(1, 9)}00",
                250_000.5 + i if i % OUTLIER_EVERY == 500 else amount,
                round(rng.uniform(18, 25), 2),
                rng.choice(("USD", "EUR", "BRL")),
                f"Order {rng.randrange(10**8):08d}".ljust(14 + padding, "."),
            )
        )
    return ledger


def expected_findings(rows: int) -> int:
    """For a multiple of 1,000 rows: an extreme amount is found by both outlier tests."""
    return rows // MISSING_EVERY + 2 * (rows // OUTLIER_EVERY) + BENFORD_COLUMNS


def write_xlsx(path: Path, rows: Sequence[Row]) -> None:
    workbook = openpyxl.Workbook(write_only=True)
    sheet = workbook.create_sheet("Ledger")
    sheet.append(LEDGER_COLUMNS)
    for row in rows:
        sheet.append([None if value == "" else value for value in row])
    workbook.save(path)


def write_large_csv(path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(LEDGER_COLUMNS)
        writer.writerows(ledger_rows(LARGE_CSV_ROWS, padding=LARGE_CSV_PADDING))


def batch(transactions: int, *, seed: int = SEED, padding: int = 0) -> dict[str, Any]:
    """The body of `POST /batches`; the scenarios set `sync` themselves."""
    rng = random.Random(seed)  # noqa: S311 - test data, not a secret
    start = datetime(2026, 1, 5, 8)
    return {
        "batch_name": "Load run disbursements",
        "currency": "USD",
        "transactions": [
            {
                "transaction_id": f"TX-{i:06d}",
                "timestamp": f"{(start + timedelta(hours=i)).isoformat()}Z",
                "amount": 250_000.5 + i
                if i % FLAGGED_EVERY == 50
                else round(rng.uniform(900, 1_700), 2),
                "counterparty": f"Vendor {i:06d}",
                "category": "Supplies",
                "description": f"Order {rng.randrange(10**8):08d}".ljust(14 + padding, "."),
            }
            for i in range(transactions)
        ],
    }


def main(argv: Sequence[str]) -> None:
    directory = Path(argv[0])
    write_xlsx(directory / "ledger_100k.xlsx", ledger_rows(FULL_LEDGER_ROWS))
    write_large_csv(directory / "ledger_2mb.csv")
    (directory / "batch_1000.json").write_text(json.dumps(batch(1_000)))
    (directory / "batch_large.json").write_text(
        json.dumps(batch(1_000, padding=LARGE_BATCH_PADDING))
    )
    expected = {
        "ledger_100k.xlsx": expected_findings(FULL_LEDGER_ROWS),
        "ledger_2mb.csv": expected_findings(LARGE_CSV_ROWS),
        "demo_ledger_anomalies.csv": SMALL_LEDGER_FINDINGS,
        "batch_1000.json": EXPECTED_FLAGGED,
        "batch_large.json": EXPECTED_FLAGGED,
    }
    (directory / "expected.json").write_text(json.dumps(expected))


if __name__ == "__main__":
    main(sys.argv[1:])
