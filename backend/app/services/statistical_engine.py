"""Deterministic statistical audit of one spreadsheet (feature 002, US2; research.md section 4).

`audit_spreadsheet` is pure and synchronous: bytes in, an `AuditOutcome` out. The background
worker runs it in a thread. Identical input always yields identical output, so every iteration
below follows column order and row order, and floating-point sums run in a fixed order.

A finding names its row by the number a spreadsheet shows beside it (`_Table.row_numbers`): the
header and blank rows count, and a CSV record is one row whatever line breaks its fields hold.
Row counts and ratios are about the data rows only. Findings on a column or on its header have
`row_index = None`.

Memory: the table is held once, row-major. Columns are profiled one at a time and keep only
their numeric arrays. Findings are streamed: they are counted as they are produced and only the
top `max_persisted_anomalies` (by the canonical rank) are kept.
"""

import csv
import functools
import heapq
import io
import itertools
import math
import operator
import re
import unicodedata
import zipfile
from array import array
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any, Literal, get_args

import numpy as np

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
    is_dangerous_xlsx_formula,
    is_formula_injection,
    neutralize_formula_value,
    physical_row_cap,
    sanitize_headers,
)
from app.services.workbook_guard import LedgerWorkbook, WorkbookLimitError

# --- Thresholds (research.md section 4) --------------------------------------------------------

BENFORD_MIN_SAMPLE_SIZE = 30
BENFORD_CRITICAL_VALUE = 15.507313  # chi-square, alpha = 0.05, df = 8
BENFORD_HIGH_CRITICAL_VALUE = 20.090235  # chi-square, alpha = 0.01, df = 8
BENFORD_DEGREES_OF_FREEDOM = 8
BENFORD_EXPECTED_RATIOS = tuple(math.log10(1 + 1 / digit) for digit in range(1, 10))
# Sorted unique values are checked for an arithmetic sequence only when this share is unique.
BENFORD_SEQUENCE_UNIQUE_RATIO = 0.9
# Feature 005: sorted unique values are a sequence when this share of their steps equals the
# modal step (a filtered ID export such as 5000..5199 without 5100).
BENFORD_SEQUENCE_MODAL_STEP_RATIO = 0.95
# Steps within this fraction of the largest value are one step (float noise in 0.01 steps).
BENFORD_SEQUENCE_STEP_RTOL = 1e-9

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

# Header tokens are compared without accents: `preco` also stands for `Preço`.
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
        "email",
        "po",
        # Feature 005: voucher, check (cheque) and line-item numbers, and sequence counters.
        "voucher",
        "check",
        "seq",
        "line",
        # Portuguese: number, invoice, order, document, payment slip and cheque.
        "numero",
        "nota",
        "nf",
        "nfe",
        "fatura",
        "pedido",
        "documento",
        "doc",
        "boleto",
        "cheque",
    }
)
# Header tokens of who or what an entry is about, rather than of the entry. A ledger repeats its
# accounts, so these columns are a key only beside an identifier (specs/domain.md section 2.4).
PARTY_TOKENS = frozenset({"account", "conta", "cpf", "cnpj", "codigo", "cod", "matricula"})
# Header tokens that mark a date or period column: never an inferred key, never Benford-tested.
TEMPORAL_TOKENS = frozenset(
    {
        "date",
        "time",
        "dt",
        "created",
        "updated",
        "timestamp",
        "posted",
        "due",
        "period",
        "year",
        "month",
        "day",
        # Portuguese
        "data",
        "hora",
        "mes",
        "ano",
        "dia",
        "periodo",
        "vencimento",
        "emissao",
        "competencia",
    }
)
# A column named with one of these is in reais unless its header names another currency.
PORTUGUESE_MONETARY_TOKENS = frozenset(
    {
        "valor",
        "montante",
        "preco",
        "custo",
        "saldo",
        "pagamento",
        "receita",
        "despesa",
        "debito",
        "credito",
        "liquido",
        "bruto",
        "tarifa",
        "imposto",
        "desconto",
        "juros",
        "multa",
        "reais",
    }
)
# Header tokens of a money column (the executive report's exposure column, Feature 003).
MONETARY_TOKENS = PORTUGUESE_MONETARY_TOKENS | frozenset(
    {
        "amount",
        "total",
        "price",
        "cost",
        "balance",
        "payment",
        "usd",
        "eur",
        "gbp",
        "brl",
        "revenue",
        "expense",
        "debit",
        "credit",
        "net",
        "gross",
        "fee",
        "value",
        "claim",
    }
)
# Identifier and date words. Entity/state words (invoice, account, po, due, posted, ...) are
# allowed, so `invoice_amount` and `amount_due` are monetary (and so Benford-tested, Feature 006).
MONETARY_EXCLUSION_TOKENS = frozenset(
    {
        "id",
        "uuid",
        "code",
        "number",
        "num",
        "no",
        "sku",
        "email",
        "date",
        "time",
        "dt",
        "timestamp",
        "period",
        "year",
        "month",
        "day",
        # Portuguese: identifiers and dates, cost centers, quantities, rates and percentages.
        "codigo",
        "cod",
        "numero",
        "data",
        "hora",
        "mes",
        "ano",
        "dia",
        "periodo",
        "cpf",
        "cnpj",
        "centro",
        "quantidade",
        "qtd",
        "taxa",
        "percentual",
        "aliquota",
    }
)
# Column types that are never inferred partial-duplicate keys.
NON_KEY_TYPES: frozenset[ColumnInferredType] = frozenset({"DATETIME", "BOOLEAN", "EMPTY"})
# CSV delimiters are sniffed from the start of the decoded text; a comma is the fallback.
CSV_SNIFF_CHARS = 4096
CSV_DELIMITERS = ",;\t"
# A formula element in worksheet XML, with or without a namespace prefix (`<f>`, `<x:f t=...>`).
_FORMULA_ELEMENT = re.compile(rb"<(?:[A-Za-z_][\w.-]*:)?f[\s/>]")
_XML_SCAN_CHUNK = 1 << 20
_XML_SCAN_OVERLAP = 64  # bytes kept between chunks so a tag split across them is still found
_IS_NOT_NONE = functools.partial(operator.is_not, None)
# Cell text treated as a missing value, so one "N/A" does not turn a numeric column into text. The
# list is the default `na_values` of pandas, which many exported files follow.
NA_TOKENS = frozenset(
    {
        "#N/A",
        "#N/A N/A",
        "#NA",
        "-1.#IND",
        "-1.#QNAN",
        "-NaN",
        "-nan",
        "1.#IND",
        "1.#QNAN",
        "<NA>",
        "N/A",
        "NA",
        "NULL",
        "NaN",
        "None",
        "n/a",
        "nan",
        "null",
    }
)
# What a broken formula leaves in its cell: a missing value too, but its finding shows the error. An
# .xlsx stores the English names; a CSV saved by Excel in Portuguese has the names it displays.
EXCEL_ERROR_VALUES = frozenset(
    {
        "#CALC!",
        "#DIV/0!",
        "#N/A",
        "#NAME?",
        "#NULL!",
        "#NUM!",
        "#REF!",
        "#SPILL!",
        "#VALUE!",
        "#DESPEJAR!",
        "#N/D",
        "#NOME?",
        "#NULO!",
        "#NÚM!",
        "#VALOR!",
    }
)
_MISSING_TEXT = NA_TOKENS | EXCEL_ERROR_VALUES
# Long observed values (wide key tuples, huge cells) are cut so 1,000 findings stay small.
MAX_OBSERVED_CHARS = 500
# Duplicate groups can hold thousands of rows; details list only the first ones.
MAX_LISTED_DUPLICATE_ROWS = 100

# --- User-safe failure messages ----------------------------------------------------------------

UNREADABLE_MESSAGE = (
    "The spreadsheet could not be read. Check that it is a valid .csv or .xlsx file."
)
WORKBOOK_LIMIT_MESSAGE = (
    "The workbook holds more text, formulas or formatting than can be audited. Save only the "
    "ledger sheet as a new .xlsx or .csv file and upload that."
)
NO_DATA_ROWS_MESSAGE = "The spreadsheet has no data rows."
NO_VISIBLE_SHEET_MESSAGE = "The workbook has no visible worksheet with data."

_FORMULA_EXPECTATION = "Plain value (no leading =, +, - or @)"
_BINARY_CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0e-\x1f]")
# What stands before the decimals: a point (`1,234.56`) or a comma (`1.234,56`).
DecimalMark = Literal[".", ","]
_CURRENCY = r"(?:R\$|[$€£¥])"


def _number_pattern(mark: DecimalMark) -> re.Pattern[str]:
    """Numbers with `mark` before the decimals and the other mark between the thousands.

    A thousands group never starts with zero, so `0,123` can only have a decimal comma. The sign
    stands before or after the currency symbol, never both. No two `\\s*` may touch: a cell full of
    spaces would take quadratic time.
    """
    decimal, thousands = re.escape(mark), "," if mark == "." else r"\."
    return re.compile(
        rf"(?:(?P<sign>[+-])?\s*(?:{_CURRENCY}\s*)?|{_CURRENCY}\s*(?P<late_sign>[+-])\s*)"
        rf"(?P<digits>(?:[1-9]\d{{0,2}}(?:{thousands}\d{{3}})+|\d+)(?:{decimal}\d*)?|{decimal}\d+)"
        r"(?P<exponent>[eE][+-]?\d+)?(?P<percent>%)?"
    )


_NUMBERS: dict[DecimalMark, re.Pattern[str]] = {
    ".": _number_pattern("."),
    ",": _number_pattern(","),
}
# An accounting zero: `R$ -`.
_CURRENCY_ZERO = re.compile(rf"{_CURRENCY}\s*-")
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
    # For each of `rows`, the number a spreadsheet shows beside it: the header and the blank rows
    # above it count too.
    row_numbers: array[int]


def _is_blank(cell: object) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def _is_missing(cell: object) -> bool:
    """A data cell without a value: blank, an NA token such as N/A, or an Excel error."""
    return cell is None or (
        isinstance(cell, str) and (not (text := cell.strip()) or text in _MISSING_TEXT)
    )


def _missing_text(cell: object) -> str:
    """What the finding on a missing cell shows: its Excel error, or `(blank)`."""
    text = cell.strip() if isinstance(cell, str) else ""
    return text if text in EXCEL_ERROR_VALUES else "(blank)"


def _plain_cell(cell: object) -> object:
    """openpyxl returns array/data-table formulas as objects; audit them as their formula text."""
    if cell is None or isinstance(cell, str | int | float | bool | datetime | date | time):
        return cell
    text = getattr(cell, "text", None)
    return text if isinstance(text, str) else str(cell)


def _tier(is_demo: bool) -> str:
    return "demo sessions" if is_demo else "standard accounts"


def _row_limit_message(max_rows: int, *, is_demo: bool) -> str:
    return (
        f"Spreadsheet exceeds the maximum allowed row limit of {max_rows:,} rows "
        f"for {_tier(is_demo)}."
    )


def _physical_row_limit_message(max_physical_rows: int, *, is_demo: bool) -> str:
    return (
        f"Spreadsheet exceeds the maximum allowed physical row limit of {max_physical_rows:,} "
        f"rows for {_tier(is_demo)}."
    )


def _column_limit_message(max_columns: int, *, is_demo: bool) -> str:
    return (
        f"Spreadsheet exceeds the maximum allowed column limit of {max_columns:,} columns "
        f"for {_tier(is_demo)}."
    )


def _used_width(row: list[object]) -> int:
    for position in range(len(row), 0, -1):
        if not _is_blank(row[position - 1]):
            return position
    return 0


def _collect(
    rows: Iterable[list[Any]],  # csv rows are list[str]; rows are trimmed and padded in place
    sheet_name: str | None,
    *,
    max_rows: int,
    max_columns: int,
    max_physical_rows: int,
    is_demo: bool,
) -> _Table | None:
    """Header = first non-blank row; None when every row is blank. Stops past any limit.

    Every row read counts toward `max_physical_rows`, blank and styled filler rows included,
    so a sheet padded with empty rows fails before it costs more than the cap's worth of reads.

    Each row is trimmed of trailing blank cells as it is read, so ragged CSV lines and padded
    worksheet rows never inflate the table; rows are padded to the final width at the end. A
    row wider than `max_columns` fails the audit at once, before any padding or profiling.
    """
    header: list[object] | None = None
    data: list[list[object]] = []
    row_numbers = array("I")
    width = 0
    for physical, row in enumerate(rows, start=1):
        if physical > max_physical_rows:
            raise SpreadsheetAuditError(
                _physical_row_limit_message(max_physical_rows, is_demo=is_demo)
            )
        used = _used_width(row)
        if used == 0:
            continue
        if used > max_columns:
            raise SpreadsheetAuditError(_column_limit_message(max_columns, is_demo=is_demo))
        del row[used:]
        width = max(width, used)
        if header is None:
            header = row
            continue
        if len(data) == max_rows:
            raise SpreadsheetAuditError(_row_limit_message(max_rows, is_demo=is_demo))
        data.append(row)
        row_numbers.append(physical)
    if header is None:
        return None
    if not data:
        raise SpreadsheetAuditError(NO_DATA_ROWS_MESSAGE)
    for row in (header, *data):
        row.extend([None] * (width - len(row)))
    return _Table(sheet_name=sheet_name, raw_headers=header, rows=data, row_numbers=row_numbers)


def _csv_delimiter(text: str) -> str:
    """`,`, `;` or tab, sniffed from the first 4,096 characters; `,` when undecidable."""
    try:
        return csv.Sniffer().sniff(text[:CSV_SNIFF_CHARS], delimiters=CSV_DELIMITERS).delimiter
    except csv.Error:  # e.g. a single-column file
        return ","


def _load_csv(
    content: bytes, *, max_rows: int, max_columns: int, max_physical_rows: int, is_demo: bool
) -> _Table:
    # The upload check sniffs only the first 4 KiB; binary bytes anywhere are refused here.
    if _BINARY_CONTROL_BYTES.search(content):
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    # Only the delimiter is taken from the sniffed dialect. The rest stays csv.excel: a sample
    # without quotes makes the Sniffer turn off doubled-quote escapes ("He said ""hi""") and
    # would split later quoted fields.
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_csv_delimiter(text))
    try:
        table = _collect(
            reader,
            None,
            max_rows=max_rows,
            max_columns=max_columns,
            max_physical_rows=max_physical_rows,
            is_demo=is_demo,
        )
    except csv.Error as exc:  # e.g. a field over the csv module's size limit
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE) from exc
    if table is None:
        raise SpreadsheetAuditError(NO_DATA_ROWS_MESSAGE)
    return table


class _InertText(str):
    """XLSX text that starts with `=` but is no dangerous formula (research.md section 3).

    A benign formula without a cached result, or a text cell such as `=1+1`: profiled as plain
    text, never a FORMULA_INJECTION finding.
    """

    __slots__ = ()


class _CellTexts:
    """The text an XLSX table keeps besides its strings, equal text once.

    A shared string shown by a million cells must not become a million copies, and what is kept
    counts toward the workbook's text budget.
    """

    def __init__(self, workbook: LedgerWorkbook) -> None:
        self._workbook = workbook
        self._formulas: dict[str, str] = {}
        self._inert: dict[str, _InertText] = {}

    def formula(self, text: str) -> str:
        if text not in self._formulas:
            self._workbook.keep_text(text)
            self._formulas[text] = text
        return self._formulas[text]

    def inert(self, text: str) -> _InertText:
        if text not in self._inert:
            self._workbook.keep_text(text)
            self._inert[text] = _InertText(text)
        return self._inert[text]

    def plain(self, text: str) -> str:
        """`+`/`-`/`@` triggers and dangerous `=` text stay findings; other `=` text is inert."""
        if (
            is_formula_injection(text)
            and text.strip().startswith("=")
            and not is_dangerous_xlsx_formula(text)
        ):
            return self.inert(text)
        return text


def _xlsx_cell(written: object, cached: object, texts: _CellTexts) -> object:
    """One cell from the formula view (`data_only=False`) and the cached-value view.

    A formula cell reads as its formula text in the first view and as its saved result (None
    when the writer saved none) in the second; any other cell reads the same in both. A
    dangerous formula is kept as its text, so it becomes a FORMULA_INJECTION finding; a benign
    one is audited as its cached result, where "" is a missing value.
    """
    formula: str | None = None
    if isinstance(written, str):
        if written.startswith("=") and written != cached:
            formula = written
    elif written is not None and not isinstance(written, int | float | datetime | date | time):
        formula = str(_plain_cell(written))  # array / data-table formula objects
    if formula is None:
        return texts.plain(written) if isinstance(written, str) else written
    if is_dangerous_xlsx_formula(formula):
        return texts.formula(formula)
    if cached is None:
        return texts.inert(formula)
    if cached == "":
        return None
    plain = _plain_cell(cached)
    return texts.plain(plain) if isinstance(plain, str) else plain


def _has_formula_elements(content: bytes) -> bool:
    """Whether any XML part of the workbook holds a formula (`<f>`) element.

    The parts are streamed in 1 MiB chunks: a decompression, no XML parse. When the answer is
    no, the cached-value view is not read. A formula this scan missed is still read as its text
    and classified by `_CellTexts.plain`, so a dangerous one is flagged either way.
    """
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for name in archive.namelist():
            if not name.lower().endswith(".xml"):
                continue
            with archive.open(name) as part:
                tail = b""
                while chunk := part.read(_XML_SCAN_CHUNK):
                    if _FORMULA_ELEMENT.search(tail + chunk):
                        return True
                    tail = chunk[-_XML_SCAN_OVERLAP:]
    return False


def _has_value_past(
    written_row: Sequence[object], cached_row: Sequence[object], limit: int, texts: _CellTexts
) -> bool:
    """Whether a cell at 0-based position `limit` or later holds a non-blank value.

    Only stored cells are visited; the empty padding is skipped at C speed.
    """
    stored = itertools.compress(
        range(limit, len(written_row)), map(_IS_NOT_NONE, written_row[limit:])
    )
    return any(not _is_blank(_xlsx_cell(written_row[i], cached_row[i], texts)) for i in stored)


def _xlsx_rows(
    formulas: Iterable[Sequence[object]],
    cached: Iterable[Sequence[object]] | None,
    texts: _CellTexts,
    *,
    max_columns: int,
) -> Iterator[list[object]]:
    """Merge the formula and cached-value views cell by cell (`cached=None`: no formulas).

    Both views parse the same sheet XML, so rows and cells line up one to one. A row reaches to
    its last stored cell, so one styled, value-less cell at XFD makes the row 16,384 cells wide.
    The cells past position `max_columns + 1` are dropped when they are all blank; that one
    extra cell is enough for `_collect` to see a row over the column limit. A row with a value
    further right is kept whole, and `_collect` fails the audit on it.
    """
    limit = max_columns + 1
    pairs: Iterable[tuple[Sequence[object], Sequence[object]]] = (
        ((row, row) for row in formulas) if cached is None else zip(formulas, cached, strict=True)
    )
    for written_row, cached_row in pairs:
        if len(written_row) != len(cached_row):
            raise ValueError("the formula and cached-value views of a row differ in width")
        if len(written_row) > limit and not _has_value_past(written_row, cached_row, limit, texts):
            written_row, cached_row = written_row[:limit], cached_row[:limit]
        yield [
            _xlsx_cell(written, value, texts)
            for written, value in zip(written_row, cached_row, strict=True)
        ]


def _load_xlsx(
    content: bytes, *, max_rows: int, max_columns: int, max_physical_rows: int, is_demo: bool
) -> _Table:
    """The first visible worksheet that has a non-blank row.

    A sheet is read with its formulas (to find dangerous ones) and, when the workbook has any,
    side by side with the results Excel cached on save (to audit benign formulas by value).
    """
    try:
        has_formulas = _has_formula_elements(content)
        with LedgerWorkbook(content) as workbook:
            texts = _CellTexts(workbook)
            for sheet in workbook.sheets:
                if not sheet.visible:
                    continue
                table = _collect(
                    _xlsx_rows(
                        workbook.rows(sheet, cached=False),
                        workbook.rows(sheet, cached=True) if has_formulas else None,
                        texts,
                        max_columns=max_columns,
                    ),
                    sheet.title,
                    max_rows=max_rows,
                    max_columns=max_columns,
                    max_physical_rows=max_physical_rows,
                    is_demo=is_demo,
                )
                if table is not None:
                    return table
    except SpreadsheetAuditError:
        raise
    except WorkbookLimitError as exc:
        raise SpreadsheetAuditError(WORKBOOK_LIMIT_MESSAGE) from exc
    except Exception as exc:  # openpyxl raises many types (KeyError, XML and zip errors)
        raise SpreadsheetAuditError(UNREADABLE_MESSAGE) from exc
    raise SpreadsheetAuditError(NO_VISIBLE_SHEET_MESSAGE)


# --- Cell interpretation -----------------------------------------------------------------------


def _parse_number(text: str, mark: DecimalMark = ".") -> float | None:
    """Ledger number text: signs, currency, thousands, (parentheses), %, `-` and `R$ -` as zero."""
    text = text.strip()
    if text in _LEDGER_ZERO or _CURRENCY_ZERO.fullmatch(text):
        return 0.0
    negate = False
    if parenthesized := _PARENTHESIZED.fullmatch(text):
        text, negate = parenthesized["inner"].strip(), True
    match = _NUMBERS[mark].fullmatch(text)
    if match is None:
        return None
    sign = match["sign"] or match["late_sign"]
    if negate and sign:
        return None
    digits = match["digits"].replace("," if mark == "." else ".", "").replace(mark, ".")
    value = float(digits + (match["exponent"] or ""))
    if match["percent"]:
        value /= 100
    if (sign == "-") != negate:
        value = -value
    return value if math.isfinite(value) else None


def _to_number(cell: object, mark: DecimalMark = ".") -> float | None:
    if isinstance(cell, bool):
        return None
    if isinstance(cell, int | float):
        value = float(cell)
        return value if math.isfinite(value) else None
    if isinstance(cell, str):
        return _parse_number(cell, mark)
    return None


def _fitting_marks(cells: Iterable[object]) -> tuple[DecimalMark, ...]:
    """The decimal marks every value of a column can be read with; none when it is not numeric.

    Reading stops at the first value that fits neither. Missing and formula cells say nothing.
    """
    marks: tuple[DecimalMark, ...] = (".", ",")
    for cell in cells:
        if cell is None or type(cell) in (int, float):  # a number has no format to guess
            continue
        fitting = tuple(mark for mark in marks if _to_number(cell, mark) is not None)
        if fitting:
            marks = fitting
        elif not (_is_missing(cell) or _is_formula(cell)):
            return ()
    return marks


def _decimal_marks(table: _Table) -> list[DecimalMark]:
    """The decimal mark of each column (specs/domain.md section 2.3).

    A column that can be read both ways (`1.500`) follows the rest of the file: a comma when some
    column fits only the comma and none only the point. Otherwise it is read with the point.
    """
    fits = [
        _fitting_marks(row[index] for row in table.rows) for index in range(len(table.raw_headers))
    ]
    either: DecimalMark = "," if (",",) in fits and (".",) not in fits else "."
    return [marks[0] if len(marks) == 1 else either for marks in fits]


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


def _is_formula(cell: object) -> bool:
    """A FORMULA_INJECTION cell; inert XLSX text (benign `=` formulas) never is."""
    return isinstance(cell, str) and not isinstance(cell, _InertText) and is_formula_injection(cell)


def _normalized(cell: object, trimmed: dict[str, str]) -> object:
    """Comparison key for duplicates and unique counts (text is compared trimmed).

    `trimmed` holds one copy per distinct text that trimming changed: a long padded string can
    be shown by every row of an XLSX file.
    """
    if isinstance(cell, str):
        text = cell.strip()
        return text if text is cell else trimmed.setdefault(text, text)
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


def _json_safe(details: dict[str, Any]) -> dict[str, Any]:
    """PostgreSQL JSONB rejects NaN and Infinity; they are stored as null."""
    return {
        key: (None if isinstance(value, float) and not math.isfinite(value) else value)
        for key, value in details.items()
    }


# --- Columns -----------------------------------------------------------------------------------


@dataclass(slots=True)
class _Column:
    index: int
    name: str
    raw_name: str
    inferred_type: ColumnInferredType
    missing_count: int
    non_null_count: int  # includes formula cells
    unique_count: int
    # NUMERIC columns only, in row order: the parsed values and the positions of their rows in the
    # table.
    numeric_values: np.ndarray[Any, np.dtype[np.float64]]
    numeric_rows: np.ndarray[Any, np.dtype[np.int64]]


def _numbers(values: list[object], mark: DecimalMark) -> list[float] | None:
    """The values as numbers, or None as soon as one is not a number."""
    numbers: list[float] = []
    for cell in values:
        number = _to_number(cell, mark)
        if number is None:
            return None
        numbers.append(number)
    return numbers


def _infer_type(values: list[object], non_null_count: int, *, numeric: bool) -> ColumnInferredType:
    """`values` are the non-missing cells that are not formulas."""
    if non_null_count == 0:
        return "EMPTY"
    if not values:  # only formula cells, which are text
        return "CATEGORICAL"
    if numeric:
        return "NUMERIC"
    if all(_is_boolean(cell) for cell in values):
        return "BOOLEAN"
    if all(_is_datetime(cell) for cell in values):
        return "DATETIME"
    return "CATEGORICAL"


def _build_column(
    table: _Table,
    normalized_rows: list[tuple[object, ...]],
    index: int,
    name: str,
    mark: DecimalMark,
) -> _Column:
    """Formula-first: formula cells are excluded before typing and numeric coercion."""
    values: list[object] = []
    value_rows: list[int] = []
    unique: set[object] = set()
    missing = formulas = 0
    for position, (row, normalized) in enumerate(zip(table.rows, normalized_rows, strict=True)):
        cell = row[index]
        if _is_missing(cell):
            missing += 1
            continue
        unique.add(normalized[index])
        if _is_formula(cell):
            formulas += 1
        else:
            values.append(cell)
            value_rows.append(position)
    numbers = _numbers(values, mark)
    inferred = _infer_type(values, len(values) + formulas, numeric=numbers is not None)
    if inferred == "NUMERIC":
        numeric_values = np.array(numbers, dtype=np.float64)
        numeric_rows = np.array(value_rows, dtype=np.int64)
    else:
        numeric_values, numeric_rows = np.empty(0), np.empty(0, dtype=np.int64)
    return _Column(
        index=index,
        name=name,
        raw_name=header_text(table.raw_headers[index]),
        inferred_type=inferred,
        missing_count=missing,
        non_null_count=len(values) + formulas,
        unique_count=len(unique),
        numeric_values=numeric_values,
        numeric_rows=numeric_rows,
    )


def _profile(column: _Column, row_count: int) -> ColumnProfile:
    stats: dict[str, float | None] = dict.fromkeys(
        ("mean", "median", "std_dev", "min_value", "max_value", "iqr", "mad")
    )
    values = column.numeric_values
    if values.size:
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
        missing_count=column.missing_count,
        missing_ratio=column.missing_count / row_count,
        unique_count=column.unique_count,
        **stats,
    )


# --- Formula and missing-value findings --------------------------------------------------------


def _cell_findings(table: _Table, columns: list[_Column]) -> Iterator[Finding]:
    """FORMULA_INJECTION (headers and cells) and MISSING_VALUE, generated row by row."""
    for column in columns:
        raw_text = column.raw_name
        if is_formula_injection(raw_text):
            yield Finding(
                anomaly_type="FORMULA_INJECTION",
                severity="CRITICAL",
                row_index=None,
                column_name=column.name,
                observed_value=_observed(raw_text),
                expected_or_threshold="Plain header (no leading =, +, - or @)",
                details=None,
            )
        if column.inferred_type == "EMPTY":
            # One column-level finding instead of one per row.
            yield Finding(
                anomaly_type="MISSING_VALUE",
                severity="LOW",
                row_index=None,
                column_name=column.name,
                observed_value=f"0 of {len(table.rows)} rows have a value",
                expected_or_threshold="At least one value",
                details={"missing_count": len(table.rows)},
            )
    scanned = [column for column in columns if column.inferred_type != "EMPTY"]
    for row_index, row in zip(table.row_numbers, table.rows, strict=True):
        for column in scanned:
            cell = row[column.index]
            if _is_missing(cell):
                yield Finding(
                    anomaly_type="MISSING_VALUE",
                    severity="LOW",
                    row_index=row_index,
                    column_name=column.name,
                    observed_value=_missing_text(cell),
                    expected_or_threshold="A value",
                    details=None,
                )
            elif _is_formula(cell):
                yield Finding(
                    anomaly_type="FORMULA_INJECTION",
                    severity="CRITICAL",
                    row_index=row_index,
                    column_name=column.name,
                    observed_value=_observed(str(cell)),
                    expected_or_threshold=_FORMULA_EXPECTATION,
                    details=None,
                )


# --- Benford's Law -----------------------------------------------------------------------------


def _has_constant_nonzero_step(values: np.ndarray[Any, np.dtype[np.float64]]) -> bool:
    steps = np.diff(values)
    # Relative tolerance only: with an absolute one, float noise in a constant column (a first
    # step of 4e-15, then zeros) would read as a sequence.
    return steps.size > 0 and steps[0] != 0 and bool(np.allclose(steps, steps[0], atol=0.0))


def _mostly_modal_steps(unique: np.ndarray[Any, np.dtype[np.float64]]) -> bool:
    """Whether >= 95% of the steps between sorted unique values equal their modal step.

    Steps are binned by a tolerance relative to the largest value, so the float noise of a
    0.01 step does not split it into many steps; the modal bin's steps are then counted within
    one tolerance of it, so a step whose noise straddles a bin edge still counts.
    """
    steps = np.diff(unique)
    if steps.size == 0:
        return False
    tolerance = float(np.max(np.abs(unique))) * BENFORD_SEQUENCE_STEP_RTOL
    if tolerance == 0:
        return False
    bins, counts = np.unique(np.round(steps / tolerance), return_counts=True)
    modal = float(bins[int(np.argmax(counts))]) * tolerance
    if modal <= 0:
        return False
    modal_steps = int(np.count_nonzero(np.abs(steps - modal) <= tolerance))
    return modal_steps / steps.size >= BENFORD_SEQUENCE_MODAL_STEP_RATIO


def _is_arithmetic_sequence(sample: np.ndarray[Any, np.dtype[np.float64]]) -> bool:
    """Constant non-zero steps in row order, or (when nearly all unique) sorted values that step
    by the same amount at least 95% of the time."""
    if _has_constant_nonzero_step(sample):
        return True
    unique = np.unique(sample)
    return unique.size / sample.size >= BENFORD_SEQUENCE_UNIQUE_RATIO and (
        _mostly_modal_steps(unique)
    )


def _benford_ineligible(column: _Column, sample: np.ndarray[Any, np.dtype[np.float64]]) -> bool:
    """Too few values, an identifier/date header, or a sequence such as 1000, 1001, 1002...

    A monetary header (`invoice_amount`, `amount_due`) is not an identifier/date header even
    with an entity or state token in it (Feature 006).
    """
    if sample.size < BENFORD_MIN_SAMPLE_SIZE:
        return True
    if not _is_monetary_header(column.name) and _header_tokens(column.name) & (
        IDENTIFIER_TOKENS | PARTY_TOKENS | TEMPORAL_TOKENS
    ):
        return True
    return _is_arithmetic_sequence(sample)


def _benford(column: _Column) -> tuple[BenfordColumnAnalysis, Finding | None]:
    positive = column.numeric_values[column.numeric_values > 0]
    sample = [float(v) for v in positive]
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
    if _benford_ineligible(column, positive):
        # The schema has no separate status for these, so all are INSUFFICIENT_SAMPLE_SIZE.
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


def _numeric_cell(table: _Table, column: _Column, position: int) -> tuple[int, str]:
    """The row number and the text of the cell that holds the column's value at `position`."""
    row = int(column.numeric_rows[position])
    return table.row_numbers[row], _observed(_display(table.rows[row][column.index]))


def _iqr_outliers(table: _Table, column: _Column) -> Iterator[Finding]:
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
        row_index, observed = _numeric_cell(table, column, int(position))
        yield Finding(
            anomaly_type="OUTLIER_IQR",
            severity="HIGH" if value < outer_lower or value > outer_upper else "MEDIUM",
            row_index=row_index,
            column_name=column.name,
            observed_value=observed,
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


def _zscore_outliers(table: _Table, column: _Column) -> Iterator[Finding]:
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
        row_index, observed = _numeric_cell(table, column, int(position))
        yield Finding(
            anomaly_type="OUTLIER_MODIFIED_ZSCORE",
            severity="HIGH" if abs(score) > high else "MEDIUM",
            row_index=row_index,
            column_name=column.name,
            observed_value=observed,
            expected_or_threshold=f"|{score_key}| <= {threshold}",
            details=_json_safe({"value": float(values[position]), score_key: score, **context}),
        )


# --- Duplicates --------------------------------------------------------------------------------


def _group_repeats(keys: Iterable[tuple[int, object]]) -> dict[object, list[int]]:
    """Rows per repeated key (first occurrence included); unique keys cost no list."""
    first_row: dict[object, int] = {}
    repeats: dict[object, list[int]] = {}
    for row, key in keys:
        first = first_row.setdefault(key, row)
        if first != row:
            repeats.setdefault(key, [first]).append(row)
    return repeats


def _exact_duplicates(
    table: _Table, normalized_rows: list[tuple[object, ...]]
) -> Iterator[Finding]:
    groups = _group_repeats(zip(table.row_numbers, normalized_rows, strict=True))
    for rows in groups.values():
        first = rows[0]
        for row_index in rows[1:]:
            yield Finding(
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


def _header_tokens(name: str) -> set[str]:
    """The words of a header, in lower case and without accents."""
    letters = (c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return {token.lower() for token in _HEADER_TOKEN.findall("".join(letters))}


def _is_monetary_header(name: str) -> bool:
    tokens = _header_tokens(name)
    return bool(tokens & MONETARY_TOKENS) and not tokens & MONETARY_EXCLUSION_TOKENS


def _resolve_key_columns(requested: list[str] | None, columns: list[_Column]) -> list[str]:
    """Caller names (sanitized, then raw header text) first; otherwise inferred key columns.

    There is no further fallback: without identifier-named columns no key is used. Inferred
    columns that all name a party (`conta`, `account_id`) are no key either.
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
    inferred = [column.name for column in columns if _is_inferred_key(column)]
    if all(_header_tokens(name) & PARTY_TOKENS for name in inferred):
        return []
    return inferred


def _is_inferred_key(column: _Column) -> bool:
    """An identifier-named column that is not a date/period, flag, empty, or decimal measure.

    `invoice_date` is not a key, so a re-billed invoice with a new date is still a partial
    duplicate. A NUMERIC column holding fractions is a measure, not a key ("non-float").
    """
    tokens = _header_tokens(column.name)
    return (
        bool(tokens & (IDENTIFIER_TOKENS | PARTY_TOKENS))
        and not tokens & TEMPORAL_TOKENS
        and column.inferred_type not in NON_KEY_TYPES
        and not _holds_fractions(column)
    )


def _holds_fractions(column: _Column) -> bool:
    return column.inferred_type == "NUMERIC" and not bool(
        np.all(np.mod(column.numeric_values, 1) == 0)
    )


def _partial_duplicates(
    table: _Table,
    normalized_rows: list[tuple[object, ...]],
    columns: list[_Column],
    key_columns: list[str],
) -> Iterator[Finding]:
    positions = [[column.name for column in columns].index(name) for name in key_columns]
    keyed = (
        (row, tuple(normalized_rows[row][p] for p in positions))
        for row, cells in enumerate(table.rows)
        if not any(_is_missing(cells[p]) for p in positions)
    )
    for rows in _group_repeats(keyed).values():
        # Exact copies of an earlier row in the group are already DUPLICATE_EXACT findings.
        distinct: list[int] = []
        seen: set[tuple[object, ...]] = set()
        for row in rows:
            full_row = normalized_rows[row]
            if full_row not in seen:
                seen.add(full_row)
                distinct.append(row)
        if len(distinct) < 2:
            continue
        numbers = [table.row_numbers[row] for row in distinct]
        first = numbers[0]
        key_text = ", ".join(
            f"{name}={_display(table.rows[distinct[0]][p])}"
            for name, p in zip(key_columns, positions, strict=True)
        )
        for row_index in numbers[1:]:
            yield Finding(
                anomaly_type="DUPLICATE_PARTIAL",
                severity="HIGH",
                row_index=row_index,
                column_name=None,
                observed_value=_observed(key_text),
                expected_or_threshold=f"Unique key (first seen at row {first})",
                details={
                    "first_row_index": first,
                    "group_size": len(numbers),
                    "duplicate_row_indices": numbers[:MAX_LISTED_DUPLICATE_ROWS],
                    "key_columns": key_columns,
                },
            )


# --- Entry point -------------------------------------------------------------------------------


def audit_spreadsheet(
    content: bytes,
    file_format: AuditFileFormat,
    *,
    max_rows: int,
    is_demo: bool,
    max_columns: int = 100,
    max_physical_rows: int | None = None,
    key_columns: list[str] | None = None,
    max_persisted_anomalies: int = 1_000,
) -> AuditOutcome:
    """Audit one spreadsheet. Raises `SpreadsheetAuditError` with a user-safe message.

    `max_physical_rows` defaults to the tier's cap (`file_validator.physical_row_cap`).
    """
    loader = _load_csv if file_format == "CSV" else _load_xlsx
    table = loader(
        content,
        max_rows=max_rows,
        max_columns=max_columns,
        max_physical_rows=(
            physical_row_cap(is_demo=is_demo) if max_physical_rows is None else max_physical_rows
        ),
        is_demo=is_demo,
    )
    headers = sanitize_headers(table.raw_headers)
    row_count = len(table.rows)
    trimmed: dict[str, str] = {}
    normalized_rows = [tuple(_normalized(cell, trimmed) for cell in row) for row in table.rows]
    columns = [
        _build_column(table, normalized_rows, index, name, mark)
        for index, (name, mark) in enumerate(zip(headers, _decimal_marks(table), strict=True))
    ]
    numeric = [column for column in columns if column.inferred_type == "NUMERIC"]

    benford_analyses: list[BenfordColumnAnalysis] = []
    benford_findings: list[Finding] = []
    for column in numeric:
        analysis, violation = _benford(column)
        benford_analyses.append(analysis)
        if violation is not None:
            benford_findings.append(violation)

    keys = _resolve_key_columns(key_columns, columns)
    if not 1 <= len(keys) < len(columns):
        keys = []

    findings = itertools.chain(
        _cell_findings(table, columns),
        benford_findings,
        *(_iqr_outliers(table, column) for column in numeric),
        *(_zscore_outliers(table, column) for column in numeric),
        _exact_duplicates(table, normalized_rows),
        _partial_duplicates(table, normalized_rows, columns, keys) if keys else (),
    )
    counts_by_type: Counter[str] = Counter()
    counts_by_severity: Counter[str] = Counter()

    def counted(stream: Iterable[Finding]) -> Iterator[Finding]:
        for finding in stream:
            counts_by_type[finding.anomaly_type] += 1
            counts_by_severity[finding.severity] += 1
            yield finding

    # Same result as sorting everything and slicing (heapq.nsmallest is stable and the rank key
    # is total), but holds only `max_persisted_anomalies` findings at a time.
    persisted = heapq.nsmallest(max_persisted_anomalies, counted(findings), key=_rank_key)
    total = sum(counts_by_type.values())

    summary = AuditMetadataSummary(
        sheet_name=table.sheet_name,
        sanitized_headers=headers,
        key_columns_used=keys,
        total_detected_anomalies=total,
        persisted_anomaly_count=len(persisted),
        anomaly_counts_by_type={t: counts_by_type[t] for t in get_args(AnomalyType)},
        anomaly_counts_by_severity={
            s: counts_by_severity[s] for s in reversed(get_args(AnomalySeverity))
        },
        columns=[_profile(column, row_count) for column in columns],
        benford_analyses=benford_analyses,
    )
    return AuditOutcome(
        row_count=row_count,
        column_count=len(columns),
        total_anomalies=total,
        anomalies=persisted,
        metadata_summary=summary,
    )
