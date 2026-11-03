"""Deterministic statistical audit of one spreadsheet (feature 002, US2; research.md section 4).

`audit_spreadsheet` is pure and synchronous: bytes in, an `AuditOutcome` out. The background
worker runs it in a thread. Identical input always yields identical output, so every iteration
below follows column order and row order, and floating-point sums run in a fixed order.

Row indices are 1-based data rows: row 1 is the first non-blank row after the header. Blank rows
are skipped and not counted. Column-level findings have `row_index = None`.
"""

import csv
import io
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any, get_args

import numpy as np
from openpyxl import load_workbook

from app.models.anomaly import AnomalySeverity, AnomalyType
from app.models.audit_job import AuditFileFormat
from app.schemas.audit import (
    AuditMetadataSummary,
    BenfordColumnAnalysis,
    BenfordDigitStat,
    ColumnInferredType,
    ColumnProfile,
)
from app.services.file_validator import (
    header_text,
    is_formula_injection,
    neutralize_formula_value,
    sanitize_headers,
)

# --- Thresholds (research.md section 4) --------------------------------------------------------

BENFORD_MIN_SAMPLE_SIZE = 30
BENFORD_CRITICAL_VALUE = 15.507313  # chi-square, alpha = 0.05, df = 8
BENFORD_HIGH_CRITICAL_VALUE = 20.090235  # chi-square, alpha = 0.01, df = 8
BENFORD_DEGREES_OF_FREEDOM = 8
BENFORD_EXPECTED_RATIOS = tuple(math.log10(1 + 1 / digit) for digit in range(1, 10))

IQR_MIN_VALUES = 4
IQR_INNER_FENCE = 1.5
IQR_OUTER_FENCE = 3.0

MODIFIED_Z_MIN_VALUES = 3
MODIFIED_Z_CONSTANT = 0.6745
MODIFIED_Z_THRESHOLD = 3.5
MODIFIED_Z_HIGH = 5.0
STANDARD_Z_THRESHOLD = 3.0
STANDARD_Z_HIGH = 4.5

SEVERITY_WEIGHT: dict[str, int] = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}

# Header tokens that mark a column as an identifier for partial-duplicate detection.
IDENTIFIER_TOKENS = frozenset(
    {
        "id",
        "uuid",
        "code",
        "invoice",
        "inv",
        "transaction",
        "txn",
        "ref",
        "reference",
        "number",
        "num",
        "no",
        "sku",
        "account",
        "email",
        "po",
    }
)
# Long observed values (wide key tuples, huge cells) are cut so 1,000 findings stay small.
MAX_OBSERVED_CHARS = 500
# Duplicate groups can hold thousands of rows; details list only the first ones.
MAX_LISTED_DUPLICATE_ROWS = 100

# --- User-safe failure messages ----------------------------------------------------------------

UNREADABLE_MESSAGE = (
    "The spreadsheet could not be read. Check that it is a valid .csv or .xlsx file."
)
NO_DATA_ROWS_MESSAGE = "The spreadsheet has no data rows."
NO_VISIBLE_SHEET_MESSAGE = "The workbook has no visible worksheet with data."

_FORMULA_EXPECTATION = "Plain value (no leading =, +, - or @)"
_BINARY_CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0e-\x1f]")
_NUMBER = re.compile(
    r"(?P<sign>[+-])?\s*[$€£¥]?"
    r"(?P<digits>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)"
    r"(?P<exponent>[eE][+-]?\d+)?(?P<percent>%)?"
)
_PARENTHESIZED = re.compile(r"\((?P<inner>[^()]*)\)")
_LEDGER_ZERO = frozenset({"-", "+"})
_BOOLEAN_TEXT = {"true": True, "false": False}
_HEADER_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


class SpreadsheetAuditError(Exception):
    """The spreadsheet cannot be audited; `str(error)` is safe to show to the user."""


@dataclass(frozen=True, slots=True)
class Finding:
    anomaly_type: AnomalyType
    severity: AnomalySeverity
    row_index: int | None
    column_name: str | None
    observed_value: str
    expected_or_threshold: str
    details: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class AuditOutcome:
    row_count: int
    column_count: int
    total_anomalies: int  # every finding, before the persistence cap
    anomalies: list[Finding]  # ranked and capped
    metadata_summary: AuditMetadataSummary


# --- Public helpers ----------------------------------------------------------------------------


def leading_digit(value: float) -> int:
    """First significant digit of a positive number (scientific notation avoids log10 drift)."""
    return int(f"{float(value):.12e}"[0])


def benford_p_value(chi_square: float) -> float:
    """Exact upper-tail probability of a chi-square statistic with 8 degrees of freedom."""
    x = chi_square
    return math.exp(-x / 2) * (1 + x / 2 + x**2 / 8 + x**3 / 48)


def _rank_key(finding: Finding) -> tuple[int, int, int, int, str, str]:
    return (
        -SEVERITY_WEIGHT[finding.severity],
        0 if finding.row_index is None else 1,
        finding.row_index or 0,
        0 if finding.column_name is None else 1,
        finding.column_name or "",
        finding.anomaly_type,
    )


def rank_findings(findings: Iterable[Finding]) -> list[Finding]:
    """Severity descending, then row (column-level first), column (row-level first), type."""
    return sorted(findings, key=_rank_key)


# --- Loading -----------------------------------------------------------------------------------


@dataclass(slots=True)
class _Table:
    sheet_name: str | None
    raw_headers: list[object]
    rows: list[list[object]]


def _is_blank(cell: object) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def _plain_cell(cell: object) -> object:
    """openpyxl returns array/data-table formulas as objects; audit them as their formula text."""
    if cell is None or isinstance(cell, str | int | float | bool | datetime | date | time):
        return cell
    text = getattr(cell, "text", None)
    return text if isinstance(text, str) else str(cell)


def _row_limit_message(max_rows: int, *, is_demo: bool) -> str:
    tier = "demo sessions" if is_demo else "standard accounts"
    return f"Spreadsheet exceeds the maximum allowed row limit of {max_rows:,} rows for {tier}."


def _collect(
    rows: Iterable[Sequence[object]], sheet_name: str | None, *, max_rows: int, is_demo: bool
) -> _Table | None:
    """Header = first non-blank row; None when every row is blank. Stops past `max_rows`."""
    header: list[object] | None = None
    data: list[list[object]] = []
    for raw_row in rows:
        row = [_plain_cell(cell) for cell in raw_row]
        if all(_is_blank(cell) for cell in row):
            continue
        if header is None:
            header = row
            continue
        if len(data) == max_rows:
            raise SpreadsheetAuditError(_row_limit_message(max_rows, is_demo=is_demo))
        data.append(row)
    if header is None:
        return None
    if not data:
        raise SpreadsheetAuditError(NO_DATA_ROWS_MESSAGE)
    # Trailing blank cells (ragged CSV lines, padded sheet dimensions) do not make columns.
    width = max(_used_width(row) for row in (header, *data))
    return _Table(
        sheet_name=sheet_name,
        raw_headers=_fit(header, width),
        rows=[_fit(row, width) for row in data],
    )


def _used_width(row: list[object]) -> int:
    for position in range(len(row), 0, -1):
        if not _is_blank(row[position - 1]):
            return position
    return 0


def _fit(row: list[object], width: int) -> list[object]:
    return row[:width] + [None] * (width - len(row))


def _load_csv(content: bytes, *, max_rows: int, is_demo: bool) -> _Table:
    # The upload check sniffs only the first 4 KiB; binary bytes anywhere are refused here.
    if _BINARY_CONTROL_BYTES.search(content):
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    try:
        table = _collect(
            csv.reader(io.StringIO(text, newline="")), None, max_rows=max_rows, is_demo=is_demo
        )
    except csv.Error as exc:  # e.g. a field over the csv module's size limit
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE) from exc
    if table is None:
        raise SpreadsheetAuditError(NO_DATA_ROWS_MESSAGE)
    return table


def _load_xlsx(content: bytes, *, max_rows: int, is_demo: bool) -> _Table:
    """The first visible worksheet that has a non-blank row (formulas are read as text)."""
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
    except Exception as exc:  # openpyxl raises many types (KeyError, XML and zip errors)
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE) from exc
    try:
        for sheet in workbook.worksheets:
            if sheet.sheet_state != "visible":
                continue
            table = _collect(
                sheet.iter_rows(values_only=True), sheet.title, max_rows=max_rows, is_demo=is_demo
            )
            if table is not None:
                return table
    except SpreadsheetAuditError:
        raise
    except Exception as exc:
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE) from exc
    finally:
        workbook.close()
    raise SpreadsheetAuditError(NO_VISIBLE_SHEET_MESSAGE)


# --- Cell interpretation -----------------------------------------------------------------------


def _parse_number(text: str) -> float | None:
    """Ledger number text: signs, currency, thousands commas, (parentheses), %, '-' as zero."""
    text = text.strip()
    if text in _LEDGER_ZERO:
        return 0.0
    negate = False
    if parenthesized := _PARENTHESIZED.fullmatch(text):
        text, negate = parenthesized["inner"].strip(), True
    match = _NUMBER.fullmatch(text)
    if match is None or (negate and match["sign"]):
        return None
    value = float(match["digits"].replace(",", "") + (match["exponent"] or ""))
    if match["percent"]:
        value /= 100
    if (match["sign"] == "-") != negate:
        value = -value
    return value if math.isfinite(value) else None


def _to_number(cell: object) -> float | None:
    if isinstance(cell, bool):
        return None
    if isinstance(cell, int | float):
        value = float(cell)
        return value if math.isfinite(value) else None
    if isinstance(cell, str):
        return _parse_number(cell)
    return None


def _is_boolean(cell: object) -> bool:
    return isinstance(cell, bool) or (
        isinstance(cell, str) and cell.strip().lower() in _BOOLEAN_TEXT
    )


def _is_datetime(cell: object) -> bool:
    if isinstance(cell, datetime | date | time):
        return True
    if not isinstance(cell, str):
        return False
    try:
        datetime.fromisoformat(cell.strip())
    except ValueError:
        return False
    return True


def _normalized(cell: object) -> object:
    """Comparison key for duplicates and unique counts (text is compared trimmed)."""
    if isinstance(cell, str):
        return cell.strip()
    if isinstance(cell, bool):
        return ("bool", cell)  # keep TRUE apart from 1
    if isinstance(cell, int | float):
        return float(cell)
    return cell


def _display(cell: object) -> str:
    if isinstance(cell, str):
        return cell.strip()
    if isinstance(cell, bool):
        return "TRUE" if cell else "FALSE"
    if isinstance(cell, float) and cell.is_integer() and abs(cell) < 1e15:
        return str(int(cell))
    if isinstance(cell, datetime | date | time):
        return cell.isoformat()
    return str(cell)


def _observed(text: str) -> str:
    return neutralize_formula_value(text[:MAX_OBSERVED_CHARS])


def _finite(value: float | np.floating[Any]) -> float | None:
    number = float(value)
    return number if math.isfinite(number) else None


# --- Columns -----------------------------------------------------------------------------------


@dataclass(slots=True)
class _Column:
    name: str
    raw_name: str
    missing_rows: list[int] = field(default_factory=list)
    # Non-missing cells that are not formulas: (row_index, cell).
    cells: list[tuple[int, object]] = field(default_factory=list)
    formula_count: int = 0
    inferred_type: ColumnInferredType = "EMPTY"
    # NUMERIC columns only, in row order.
    numeric_rows: list[int] = field(default_factory=list)
    numeric_texts: list[str] = field(default_factory=list)
    numeric_values: np.ndarray[Any, np.dtype[np.float64]] = field(
        default_factory=lambda: np.empty(0)
    )

    @property
    def non_null_count(self) -> int:
        return len(self.cells) + self.formula_count


def _infer_type(column: _Column) -> ColumnInferredType:
    if column.non_null_count == 0:
        return "EMPTY"
    values = [cell for _, cell in column.cells]
    if not values:  # only formula cells, which are text
        return "CATEGORICAL"
    if all(_to_number(cell) is not None for cell in values):
        return "NUMERIC"
    if all(_is_boolean(cell) for cell in values):
        return "BOOLEAN"
    if all(_is_datetime(cell) for cell in values):
        return "DATETIME"
    return "CATEGORICAL"


def _scan_columns(table: _Table, headers: list[str]) -> tuple[list[_Column], list[Finding]]:
    """Formula-first scan: formula cells become findings and are left out of typing and math."""
    columns = [
        _Column(name=name, raw_name=header_text(raw))
        for name, raw in zip(headers, table.raw_headers, strict=True)
    ]
    findings: list[Finding] = []
    for column, raw in zip(columns, table.raw_headers, strict=True):
        raw_text = header_text(raw)
        if is_formula_injection(raw_text):
            findings.append(
                Finding(
                    anomaly_type="FORMULA_INJECTION",
                    severity="CRITICAL",
                    row_index=None,
                    column_name=column.name,
                    observed_value=_observed(raw_text),
                    expected_or_threshold="Plain header (no leading =, +, - or @)",
                    details=None,
                )
            )
    for row_index, row in enumerate(table.rows, start=1):
        for column, cell in zip(columns, row, strict=True):
            if _is_blank(cell):
                column.missing_rows.append(row_index)
            elif isinstance(cell, str) and is_formula_injection(cell):
                column.formula_count += 1
                findings.append(
                    Finding(
                        anomaly_type="FORMULA_INJECTION",
                        severity="CRITICAL",
                        row_index=row_index,
                        column_name=column.name,
                        observed_value=_observed(cell),
                        expected_or_threshold=_FORMULA_EXPECTATION,
                        details=None,
                    )
                )
            else:
                column.cells.append((row_index, cell))
    for column in columns:
        column.inferred_type = _infer_type(column)
        if column.inferred_type == "NUMERIC":
            column.numeric_rows = [row for row, _ in column.cells]
            column.numeric_texts = [_display(cell) for _, cell in column.cells]
            column.numeric_values = np.array(
                [_to_number(cell) for _, cell in column.cells], dtype=np.float64
            )
    return columns, findings


def _missing_findings(column: _Column, row_count: int) -> list[Finding]:
    if column.inferred_type == "EMPTY":
        # One column-level finding instead of one per row.
        return [
            Finding(
                anomaly_type="MISSING_VALUE",
                severity="LOW",
                row_index=None,
                column_name=column.name,
                observed_value=f"0 of {row_count} rows have a value",
                expected_or_threshold="At least one value",
                details={"missing_count": row_count},
            )
        ]
    return [
        Finding(
            anomaly_type="MISSING_VALUE",
            severity="LOW",
            row_index=row_index,
            column_name=column.name,
            observed_value="(blank)",
            expected_or_threshold="A value",
            details=None,
        )
        for row_index in column.missing_rows
    ]


def _profile(column: _Column, row_count: int) -> ColumnProfile:
    missing = len(column.missing_rows)
    unique = {_normalized(cell) for _, cell in column.cells}
    stats: dict[str, float | None] = dict.fromkeys(
        ("mean", "median", "std_dev", "min_value", "max_value", "iqr", "mad")
    )
    values = column.numeric_values
    if column.inferred_type == "NUMERIC" and values.size:
        with np.errstate(all="ignore"):
            median = np.median(values)
            q1, q3 = np.percentile(values, [25, 75], method="linear")
            stats = {
                "mean": _finite(values.mean()),
                "median": _finite(median),
                "std_dev": _finite(values.std(ddof=1)) if values.size > 1 else None,
                "min_value": _finite(values.min()),
                "max_value": _finite(values.max()),
                "iqr": _finite(q3 - q1),
                "mad": _finite(np.median(np.abs(values - median))),
            }
    return ColumnProfile(
        name=column.name,
        raw_name=column.raw_name,
        inferred_type=column.inferred_type,
        non_null_count=column.non_null_count,
        missing_count=missing,
        missing_ratio=missing / row_count,
        # Formula cells count as distinct values by their text.
        unique_count=len(unique) + column.formula_count,
        **stats,
    )


# --- Benford's Law -----------------------------------------------------------------------------


def _benford(column: _Column) -> tuple[BenfordColumnAnalysis, Finding | None]:
    sample = [float(v) for v in column.numeric_values if v > 0]
    size = len(sample)
    counts = [0] * 9
    for value in sample:
        counts[leading_digit(value) - 1] += 1
    distribution = [
        BenfordDigitStat(
            digit=digit,
            observed_count=count,
            observed_ratio=count / size if size else 0.0,
            expected_ratio=expected,
            expected_count=size * expected,
        )
        for digit, (count, expected) in enumerate(
            zip(counts, BENFORD_EXPECTED_RATIOS, strict=True), start=1
        )
    ]
    if size < BENFORD_MIN_SAMPLE_SIZE:
        analysis = BenfordColumnAnalysis(
            column_name=column.name,
            eligible=False,
            sample_size=size,
            chi_square=None,
            p_value=None,
            critical_value=BENFORD_CRITICAL_VALUE,
            conforms=None,
            status="INSUFFICIENT_SAMPLE_SIZE",
            digit_distribution=distribution,
        )
        return analysis, None

    chi_square = 0.0
    for count, expected in zip(counts, BENFORD_EXPECTED_RATIOS, strict=True):
        expected_count = size * expected
        chi_square += (count - expected_count) ** 2 / expected_count
    p_value = benford_p_value(chi_square)
    violation = chi_square > BENFORD_CRITICAL_VALUE
    analysis = BenfordColumnAnalysis(
        column_name=column.name,
        eligible=True,
        sample_size=size,
        chi_square=chi_square,
        p_value=p_value,
        critical_value=BENFORD_CRITICAL_VALUE,
        conforms=not violation,
        status="VIOLATION" if violation else "CONFORMS",
        digit_distribution=distribution,
    )
    if not violation:
        return analysis, None
    finding = Finding(
        anomaly_type="BENFORD_VIOLATION",
        severity="HIGH" if chi_square > BENFORD_HIGH_CRITICAL_VALUE else "MEDIUM",
        row_index=None,
        column_name=column.name,
        observed_value=f"chi_square={chi_square:.4f}, p_value={p_value:.4g}",
        expected_or_threshold=(
            f"chi_square <= {BENFORD_CRITICAL_VALUE} "
            f"(alpha = 0.05, df = {BENFORD_DEGREES_OF_FREEDOM})"
        ),
        details={
            "chi_square": chi_square,
            "p_value": p_value,
            "sample_size": size,
            "critical_value": BENFORD_CRITICAL_VALUE,
            "degrees_of_freedom": BENFORD_DEGREES_OF_FREEDOM,
            "observed_counts": counts,
        },
    )
    return analysis, finding


# --- Outliers ----------------------------------------------------------------------------------


def _iqr_outliers(column: _Column) -> Iterator[Finding]:
    values = column.numeric_values
    if values.size < IQR_MIN_VALUES:
        return
    with np.errstate(all="ignore"):
        q1, q3 = (float(q) for q in np.percentile(values, [25, 75], method="linear"))
        iqr = q3 - q1
        if not (math.isfinite(iqr) and iqr > 0):
            return
        lower, upper = q1 - IQR_INNER_FENCE * iqr, q3 + IQR_INNER_FENCE * iqr
        outer_lower, outer_upper = q1 - IQR_OUTER_FENCE * iqr, q3 + IQR_OUTER_FENCE * iqr
    for position in np.flatnonzero((values < lower) | (values > upper)):
        value = float(values[position])
        yield Finding(
            anomaly_type="OUTLIER_IQR",
            severity="HIGH" if value < outer_lower or value > outer_upper else "MEDIUM",
            row_index=column.numeric_rows[position],
            column_name=column.name,
            observed_value=_observed(column.numeric_texts[position]),
            expected_or_threshold=f"Within [{_display(lower)}, {_display(upper)}]",
            details=_json_safe(
                {
                    "value": value,
                    "q1": q1,
                    "q3": q3,
                    "iqr": iqr,
                    "iqr_lower": lower,
                    "iqr_upper": upper,
                    "outer_lower": outer_lower,
                    "outer_upper": outer_upper,
                }
            ),
        )


def _zscore_outliers(column: _Column) -> Iterator[Finding]:
    values = column.numeric_values
    if values.size < MODIFIED_Z_MIN_VALUES:
        return
    with np.errstate(all="ignore"):
        median = float(np.median(values))
        mad = float(np.median(np.abs(values - median)))
        if mad > 0:
            scores = MODIFIED_Z_CONSTANT * (values - median) / mad
            threshold, high = MODIFIED_Z_THRESHOLD, MODIFIED_Z_HIGH
            context: dict[str, Any] = {"median": median, "mad": mad}
            score_key = "modified_z_score"
        else:
            std = float(values.std(ddof=1))
            if not (math.isfinite(std) and std > 0):
                return
            mean = float(values.mean())
            scores = (values - mean) / std
            threshold, high = STANDARD_Z_THRESHOLD, STANDARD_Z_HIGH
            context = {"method": "standard_zscore_fallback", "mean": mean, "std_dev": std}
            score_key = "z_score"
        flagged = np.flatnonzero(np.abs(scores) > threshold)
    for position in flagged:
        score = float(scores[position])
        yield Finding(
            anomaly_type="OUTLIER_MODIFIED_ZSCORE",
            severity="HIGH" if abs(score) > high else "MEDIUM",
            row_index=column.numeric_rows[position],
            column_name=column.name,
            observed_value=_observed(column.numeric_texts[position]),
            expected_or_threshold=f"|{score_key}| <= {threshold}",
            details=_json_safe({"value": float(values[position]), score_key: score, **context}),
        )


def _json_safe(details: dict[str, Any]) -> dict[str, Any]:
    """PostgreSQL JSONB rejects NaN and Infinity; they are stored as null."""
    return {
        key: (None if isinstance(value, float) and not math.isfinite(value) else value)
        for key, value in details.items()
    }


# --- Duplicates --------------------------------------------------------------------------------


def _exact_duplicates(normalized_rows: list[tuple[object, ...]]) -> list[Finding]:
    groups: dict[tuple[object, ...], list[int]] = {}
    for row_index, row in enumerate(normalized_rows, start=1):
        groups.setdefault(row, []).append(row_index)
    findings: list[Finding] = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        first = rows[0]
        for row_index in rows[1:]:
            findings.append(
                Finding(
                    anomaly_type="DUPLICATE_EXACT",
                    severity="MEDIUM",
                    row_index=row_index,
                    column_name=None,
                    observed_value=f"Same values as row {first} in every column",
                    expected_or_threshold="Unique row",
                    details={
                        "first_row_index": first,
                        "group_size": len(rows),
                        "duplicate_row_indices": rows[:MAX_LISTED_DUPLICATE_ROWS],
                    },
                )
            )
    return findings


def _header_tokens(name: str) -> set[str]:
    return {token.lower() for token in _HEADER_TOKEN.findall(name)}


def _resolve_key_columns(requested: list[str] | None, columns: list[_Column]) -> list[str]:
    """Caller names (sanitized, then raw header text) first; otherwise identifier columns.

    Inferred identifier columns must be "non-float" (research.md section 4): a NUMERIC column
    holding fractional values is a measure, not a key.
    """
    names = [column.name for column in columns]
    by_raw: dict[str, str] = {}
    for column in columns:
        by_raw.setdefault(column.raw_name, column.name)
    chosen: list[str] = []
    for name in requested or []:
        match = name if name in names else by_raw.get(name)
        if match is not None and match not in chosen:
            chosen.append(match)
    if chosen:
        return chosen
    return [
        column.name
        for column in columns
        if _header_tokens(column.name) & IDENTIFIER_TOKENS and not _holds_fractions(column)
    ]


def _holds_fractions(column: _Column) -> bool:
    return column.inferred_type == "NUMERIC" and not bool(
        np.all(np.mod(column.numeric_values, 1) == 0)
    )


def _partial_duplicates(
    table: _Table,
    normalized_rows: list[tuple[object, ...]],
    columns: list[_Column],
    key_columns: list[str],
) -> list[Finding]:
    positions = [[column.name for column in columns].index(name) for name in key_columns]
    groups: dict[tuple[object, ...], list[int]] = {}
    for row_index, row in enumerate(table.rows, start=1):
        if any(_is_blank(row[p]) for p in positions):
            continue
        key = tuple(normalized_rows[row_index - 1][p] for p in positions)
        groups.setdefault(key, []).append(row_index)

    findings: list[Finding] = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        # Exact copies of an earlier row in the group are already DUPLICATE_EXACT findings.
        distinct: list[int] = []
        seen: set[tuple[object, ...]] = set()
        for row_index in rows:
            full_row = normalized_rows[row_index - 1]
            if full_row not in seen:
                seen.add(full_row)
                distinct.append(row_index)
        if len(distinct) < 2:
            continue
        first = distinct[0]
        key_text = ", ".join(
            f"{name}={_display(table.rows[first - 1][p])}"
            for name, p in zip(key_columns, positions, strict=True)
        )
        for row_index in distinct[1:]:
            findings.append(
                Finding(
                    anomaly_type="DUPLICATE_PARTIAL",
                    severity="HIGH",
                    row_index=row_index,
                    column_name=None,
                    observed_value=_observed(key_text),
                    expected_or_threshold=f"Unique key (first seen at row {first})",
                    details={
                        "first_row_index": first,
                        "group_size": len(distinct),
                        "duplicate_row_indices": distinct[:MAX_LISTED_DUPLICATE_ROWS],
                        "key_columns": key_columns,
                    },
                )
            )
    return findings


# --- Entry point -------------------------------------------------------------------------------


def audit_spreadsheet(
    content: bytes,
    file_format: AuditFileFormat,
    *,
    max_rows: int,
    is_demo: bool,
    key_columns: list[str] | None = None,
    max_persisted_anomalies: int = 1_000,
) -> AuditOutcome:
    """Audit one spreadsheet. Raises `SpreadsheetAuditError` with a user-safe message."""
    loader = _load_csv if file_format == "CSV" else _load_xlsx
    table = loader(content, max_rows=max_rows, is_demo=is_demo)
    headers = sanitize_headers(table.raw_headers)
    row_count = len(table.rows)

    columns, findings = _scan_columns(table, headers)
    benford_analyses: list[BenfordColumnAnalysis] = []
    for column in columns:
        findings.extend(_missing_findings(column, row_count))
        if column.inferred_type != "NUMERIC":
            continue
        analysis, violation = _benford(column)
        benford_analyses.append(analysis)
        if violation is not None:
            findings.append(violation)
        findings.extend(_iqr_outliers(column))
        findings.extend(_zscore_outliers(column))

    normalized_rows = [tuple(_normalized(cell) for cell in row) for row in table.rows]
    findings.extend(_exact_duplicates(normalized_rows))
    keys = _resolve_key_columns(key_columns, columns)
    if not 1 <= len(keys) < len(columns):
        keys = []
    if keys:
        findings.extend(_partial_duplicates(table, normalized_rows, columns, keys))

    ranked = rank_findings(findings)
    persisted = ranked[:max_persisted_anomalies]
    counts_by_type = dict.fromkeys(get_args(AnomalyType), 0)
    counts_by_severity = dict.fromkeys(get_args(AnomalySeverity)[::-1], 0)
    for finding in ranked:
        counts_by_type[finding.anomaly_type] += 1
        counts_by_severity[finding.severity] += 1

    summary = AuditMetadataSummary(
        sheet_name=table.sheet_name,
        sanitized_headers=headers,
        key_columns_used=keys,
        total_detected_anomalies=len(ranked),
        persisted_anomaly_count=len(persisted),
        anomaly_counts_by_type=counts_by_type,
        anomaly_counts_by_severity=counts_by_severity,
        columns=[_profile(column, row_count) for column in columns],
        benford_analyses=benford_analyses,
    )
    return AuditOutcome(
        row_count=row_count,
        column_count=len(columns),
        total_anomalies=len(ranked),
        anomalies=persisted,
        metadata_summary=summary,
    )
