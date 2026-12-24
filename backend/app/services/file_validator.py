"""Synchronous upload checks for `POST /api/v1/audits` and the header/formula sanitizers.

Upload validation follows research.md section 2: a bounded, chunked read against the user's
tier cap (413), then extension, magic-byte and container checks (422). Nothing is parsed here;
the background engine reads the rows. Sanitization follows research.md section 3 and the
domain invariants: headers are trimmed, given fallback names, neutralized and disambiguated, and
cells starting with `=`, `+`, `-` or `@` are prefixed with `'`, except signed numbers and the
lone `-`/`+` that ledgers use for a zero balance.
"""

import asyncio
import io
import math
import re
import unicodedata
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from fastapi import UploadFile, status

from app.core.config import Settings
from app.core.exceptions import AppError, ErrorCode
from app.models.audit_job import AuditFileFormat

UPLOAD_CHUNK_BYTES = 64 * 1024
CSV_SNIFF_BYTES = 4096
MAX_FILENAME_LENGTH = 255  # audit_jobs.filename is VARCHAR(255)
MAX_HEADER_LENGTH = 255  # anomalies.column_name is VARCHAR(255)
# Feature 005: every physical row read (blank and styled filler rows too) counts toward these,
# so a sparse sheet cannot spend CPU on millions of empty rows. Header and data rows count too.
MAX_PHYSICAL_ROWS_STANDARD = 250_000
MAX_PHYSICAL_ROWS_DEMO = 62_500
_BYTES_PER_MB = 1024 * 1024

FORMAT_BY_EXTENSION: dict[str, AuditFileFormat] = {".csv": "CSV", ".xlsx": "XLSX"}
ZIP_LOCAL_HEADER = b"PK\x03\x04"
# Formats that must never be accepted as CSV text, whatever the file is called.
BINARY_SIGNATURES = (
    ZIP_LOCAL_HEADER,
    b"MZ",  # Windows PE executable
    b"\x7fELF",  # Linux executable
    b"%PDF",
    b"\xd0\xcf\x11\xe0",  # OLE2 compound file (legacy .xls/.doc)
    b"\x89PNG",
    b"\xff\xd8\xff",  # JPEG
)
# NUL and non-text C0 controls; tab, LF, VT, FF and CR are allowed.
_BINARY_CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0e-\x1f]")
_NON_WHITESPACE = re.compile(rb"\S")
_LINE_BREAK = re.compile(rb"[\r\n]")
_WORKSHEET_ENTRY = re.compile(r"xl/worksheets/sheet[^/]*\.xml")
OOXML_CONTENT_TYPES = "[Content_Types].xml"

FORMULA_TRIGGERS = ("=", "+", "-", "@")
# Ledger text that starts with a sign but is not a formula (matched against the stripped cell):
# a lone `-`/`+` (a GAAP/IFRS zero-balance placeholder) or a signed number or currency amount
# such as -125.50, - 125.50, +12.5%, -$1,200.00 or -1.5e3, or with a decimal comma: -1.245,80,
# -R$ 1.245,80. The mantissa needs a digit, so "-e5" (a cell reference to Excel) is not mistaken
# for a number.
_SIGNED_NUMBER_OR_PLACEHOLDER = re.compile(
    r"[+-](?:\s*(?:(?:R\$|[$€£¥])\s*)?"
    r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+|(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d*)?|,\d+)"
    r"(?:[eE][+-]?\d+)?%?)?"
)
# Formula content that reaches outside the workbook (research.md section 3, T029b). A `|` is DDE
# (`program|topic!item`); a plain `Sheet2!A1` bang is an in-workbook reference and is not
# matched. IMAGE (also `_xlfn.IMAGE`) fetches a remote picture; REGISTER loads an XLM/DLL entry
# point.
_DANGEROUS_XLSX_FORMULA = re.compile(
    r"\|"
    r"|\b(?:WEBSERVICE|FILTERXML|HYPERLINK|CALL|REGISTER(?:\.ID)?|EXEC|SYSTEM|SHELL|RTD|INFO"
    r"|(?:_xlfn\.)?IMAGE)\s*\("
    r"|\b(?:https?|ftp|file)://"
    r"|\\\\",
    re.IGNORECASE,
)
# Feature 005: a command word is dangerous only where Excel would run it, right after the
# formula prefix (`=cmd`, `@ powershell`) or before a DDE `|` / `!` (`cmd|' /C calc'!A0`).
# It is looked for once the string literals are removed, so `=VLOOKUP("cmd",A:B,2)` is benign.
_COMMAND_WORDS = r"(?:cmd|powershell|pwsh|msexe|sh|bash)"
_EXECUTED_COMMAND_WORD = re.compile(
    rf"^[=+\-@]\s*{_COMMAND_WORDS}\b|\b{_COMMAND_WORDS}\s*[|!]", re.IGNORECASE
)
# A `[` marks another workbook (`[1]Sheet1!A1`, `'C:\dir\[book.xlsx]Sheet'!A1`), except in a string
# literal and in a structured reference to a Table of this one. In a column name `[`, `]`, `'` and
# `#` are escaped with `'`, and so is a leading `@`, which means "this row" by itself.
_COLUMN = r"(?:[^\[\]'#@]|'[\[\]'#@])(?:[^\[\]'#]|'[\[\]'#@])*+"
_ITEM = r"#(?:All|Data|Headers|Totals|This Row)"
_THIS_ROW = rf"@(?:{_COLUMN}|\[{_COLUMN}\](?::\[{_COLUMN}\])?)?"
_MORE_PARTS = rf"(?:\s*+[,:]\s*+\[(?:{_ITEM}|{_COLUMN})\])*+\s*+"
_NAMED = (
    rf"[^\W\d][\w.]*+"
    rf"\[(?:{_ITEM}|{_THIS_ROW}|{_COLUMN}|\s*+\[(?:{_ITEM}|{_COLUMN})\]{_MORE_PARTS})?\]"
)
# Without the Table's name `[Amount]` would read like the `[1]` of a link: only `@` and `#` forms.
_UNNAMED = rf"\[(?:{_ITEM}|{_THIS_ROW}|\s*+\[{_ITEM}\]{_MORE_PARTS})\]"
# What a formula quotes or names, read in one pass so that a quote inside one kind of span never
# opens another. Excel escapes a quote by doubling it (`"say ""hi"""`, `'Bob''s'!A1`). A structured
# reference touches no `!`, quote or name, or it is part of a link (`Book.xlsx!Table1[Amount]`).
# The possessive quantifiers keep hostile text linear.
_FORMULA_SPANS = re.compile(
    r"(?P<quoted>'(?:[^']|'')*+')"
    r'|(?P<literal>"(?:[^"]|"")*+")'
    rf"|(?P<table>(?<![\w.!'\\])(?:{_NAMED}|{_UNNAMED})(?![\w.!']))",
    re.IGNORECASE,
)
# INDIRECT (also `_xlfn.INDIRECT`) turns text into a reference.
_INDIRECT_CALL = re.compile(r"\bINDIRECT\s*\(", re.IGNORECASE)
_PANDAS_PLACEHOLDER = re.compile(r"Unnamed:\s*\d+")
_WHITESPACE_OR_CONTROL = re.compile(r"[\s\x00-\x1f\x7f]+")


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    filename: str
    file_format: AuditFileFormat
    content: bytes

    @property
    def size_bytes(self) -> int:
        return len(self.content)


def physical_row_cap(*, is_demo: bool) -> int:
    """The tier's physical row cap: 62,500 rows for demo sessions, 250,000 for standard users."""
    return MAX_PHYSICAL_ROWS_DEMO if is_demo else MAX_PHYSICAL_ROWS_STANDARD


def max_upload_bytes(settings: Settings, *, is_demo: bool) -> int:
    """The tier cap: 5 MB for demo sessions, 25 MB for standard users (by default)."""
    return settings.MAX_UPLOAD_BYTES_DEMO if is_demo else settings.MAX_UPLOAD_BYTES_STANDARD


def _invalid(detail: str) -> AppError:
    return AppError(
        ErrorCode.AUDIT_FILE_INVALID, detail, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
    )


def _too_large(max_bytes: int) -> AppError:
    return AppError(
        ErrorCode.AUDIT_FILE_TOO_LARGE,
        f"The file exceeds the maximum upload size of {max_bytes / _BYTES_PER_MB:g} MB.",
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
    )


def sanitize_filename(raw: str) -> str:
    """Display name: the basename without control/format characters, at most 255 characters."""
    name = re.split(r"[\\/]", raw)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch) not in {"Cc", "Cf"}).strip()
    if len(name) <= MAX_FILENAME_LENGTH:
        return name
    suffix = PurePosixPath(name).suffix
    return name[: MAX_FILENAME_LENGTH - len(suffix)] + suffix


def _format_of(filename: str) -> AuditFileFormat:
    file_format = FORMAT_BY_EXTENSION.get(PurePosixPath(filename.lower()).suffix)
    if file_format is None:
        raise _invalid("Unsupported file type. Upload a .csv or .xlsx spreadsheet.")
    return file_format


async def _read_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read in 64 KiB chunks and stop as soon as the cap is exceeded."""
    buffer = bytearray()
    while chunk := await upload.read(UPLOAD_CHUNK_BYTES):
        buffer += chunk
        if len(buffer) > max_bytes:
            raise _too_large(max_bytes)
    return bytes(buffer)


def _has_header_and_data_row(content: bytes) -> bool:
    """Two non-blank lines, found with linear scans (no backtracking regex on huge lines)."""
    first = _NON_WHITESPACE.search(content)
    if first is None:
        return False
    line_end = _LINE_BREAK.search(content, first.start())
    return line_end is not None and _NON_WHITESPACE.search(content, line_end.end()) is not None


def _check_csv(content: bytes) -> None:
    head = content[:CSV_SNIFF_BYTES]
    if head.startswith(BINARY_SIGNATURES) or _BINARY_CONTROL_BYTES.search(head):
        raise _invalid("The file content is not CSV text.")
    if not _has_header_and_data_row(content):
        raise _invalid("A CSV file needs a header row and at least one data row.")


def _check_xlsx(content: bytes, max_uncompressed_bytes: int) -> None:
    not_a_workbook = "The file is not a valid .xlsx workbook."
    if not content.startswith(ZIP_LOCAL_HEADER):
        raise _invalid(not_a_workbook)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
    except (zipfile.BadZipFile, EOFError, OSError, ValueError) as exc:
        raise _invalid(not_a_workbook) from exc

    names = {member.filename for member in members}
    if OOXML_CONTENT_TYPES not in names or not any(map(_WORKSHEET_ENTRY.fullmatch, names)):
        raise _invalid(not_a_workbook)
    # zipfile never inflates a member past its declared size, so the declared sizes bound
    # what the parser can later decompress.
    if sum(member.file_size for member in members) > max_uncompressed_bytes:
        raise _invalid("The workbook expands beyond the allowed uncompressed size.")


async def validate_uploaded_spreadsheet(
    upload: UploadFile, *, max_bytes: int, max_uncompressed_bytes: int
) -> ValidatedUpload:
    """Return the checked upload, or raise 413 `AUDIT_FILE_TOO_LARGE` / 422 `AUDIT_FILE_INVALID`."""
    filename = sanitize_filename(upload.filename or "")
    file_format = _format_of(filename)
    content = await _read_bounded(upload, max_bytes)
    if not content:
        raise _invalid("The file is empty.")
    # Scanning up to 25 MB (or a large ZIP directory) would stall the event loop.
    if file_format == "CSV":
        await asyncio.to_thread(_check_csv, content)
    else:
        await asyncio.to_thread(_check_xlsx, content, max_uncompressed_bytes)
    return ValidatedUpload(filename=filename, file_format=file_format, content=content)


# --- Header and formula sanitization (reused by the statistical engine) ------------------------


def is_formula_injection(value: object) -> bool:
    """True for text that a spreadsheet would run as a formula.

    Lone `-`/`+` placeholders (also padded with whitespace) and signed numbers, with or without
    whitespace after the sign, are exempt.
    """
    if not isinstance(value, str):
        return False
    text = value.strip()
    return (
        text.startswith(FORMULA_TRIGGERS) and _SIGNED_NUMBER_OR_PLACEHOLDER.fullmatch(text) is None
    )


def _set_aside(formula: str, *kinds: str) -> str:
    """The formula with `""` in place of its spans of these kinds (groups of `_FORMULA_SPANS`)."""
    return _FORMULA_SPANS.sub(lambda span: '""' if span.lastgroup in kinds else span[0], formula)


def _may_leave_the_workbook(formula: str) -> bool:
    """Whether a `[` is left once the harmless ones, in Tables and literals, are set aside.

    What is not recognised counts as a link: a mistake is a false alarm, never a missed link.
    """
    if "[" not in formula:
        return False
    kinds = ("table",) if _INDIRECT_CALL.search(formula) else ("table", "literal")
    return "[" in _set_aside(formula, *kinds)


def is_dangerous_xlsx_formula(value: object) -> bool:
    """True for formula text that runs commands or reaches outside the workbook.

    DDE (`=cmd|' /C calc'!A0`), command names where they run (right after the formula prefix,
    or before `|` / `!`, outside string literals), WEBSERVICE/FILTERXML/HYPERLINK/CALL/REGISTER/
    REGISTER.ID/EXEC/SYSTEM/SHELL/RTD/INFO/IMAGE calls, URIs, UNC paths and external workbook
    references. Plain computations (`=SUM(A1:A9)`, `=A2*B2`, `=Rates!B4`), structured references
    (`=SUM(Table1[Amount])`) and command words or brackets inside a string literal
    (`=VLOOKUP("cmd",A:B,2)`, `=TEXT(A2,"[h]:mm")`) are not dangerous. Only text that starts with a
    formula trigger (`=`, `+`, `-`, `@`) can be dangerous.
    """
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text.startswith(FORMULA_TRIGGERS):
        return False
    if _DANGEROUS_XLSX_FORMULA.search(text) is not None or _may_leave_the_workbook(text):
        return True
    code = _set_aside(text, "literal") if '"' in text else text
    return _EXECUTED_COMMAND_WORD.search(code) is not None


def neutralize_formula_value(value: str) -> str:
    """Prefix formula text with `'` so spreadsheet software shows it instead of running it."""
    return f"'{value}" if is_formula_injection(value) else value


def header_text(raw: object) -> str:
    """A header cell as text: trimmed, with whitespace/control runs collapsed to one space."""
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return ""
    return _WHITESPACE_OR_CONTROL.sub(" ", str(raw)).strip()


def sanitize_headers(raw_headers: Sequence[object]) -> list[str]:
    """Trim, fall back to `column_{i}`, neutralize formulas and disambiguate with `_2`, `_3`..."""
    taken: set[str] = set()
    # Next suffix to try per base name. Every `name_k` below it is already taken, so probing
    # resumes there instead of at `_2` (a header of 50,000 identical names stays linear).
    next_copy: dict[str, int] = {}
    headers: list[str] = []
    for position, raw in enumerate(raw_headers, start=1):
        name = header_text(raw)
        if not name or _PANDAS_PLACEHOLDER.fullmatch(name):
            name = f"column_{position}"
        name = neutralize_formula_value(name)[:MAX_HEADER_LENGTH]
        candidate = name
        if candidate in taken:
            copy = next_copy.get(name, 2)
            while (candidate := _with_suffix(name, copy)) in taken:
                copy += 1
            next_copy[name] = copy + 1
        taken.add(candidate)
        headers.append(candidate)
    return headers


def _with_suffix(name: str, copy: int) -> str:
    suffix = f"_{copy}"
    return name[: MAX_HEADER_LENGTH - len(suffix)] + suffix
