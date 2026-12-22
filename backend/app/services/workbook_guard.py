"""Read the ledger sheets of an .xlsx workbook within a fixed memory and work budget.

openpyxl streams worksheet rows, but keeps the workbook-level parts and whatever a sheet holds
outside its rows, and a workbook of a few hundred KB can inflate to 250 MiB of it. So:

- only the parts an audit needs are read (sheet list, date formats, shared strings, rows), once,
  for both views of the sheets: formulas as written and the results saved with them;
- every XML part goes through `_GuardedPart`, which follows the same bytes with a second expat
  parser and stops before openpyxl sees what would exceed a limit;
- the text cells keep, the text they show and the formulas they share are counted.

The limits sit well above what a ledger within the documented row, column and size caps needs.
"""

import io
import sys
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from types import TracebackType
from typing import Any, Self
from xml.etree.ElementTree import Element, iterparse
from xml.parsers import expat

from openpyxl.cell.text import Text
from openpyxl.reader.excel import ExcelReader
from openpyxl.styles.numbers import builtin_format_code, is_date_format, is_timedelta_format
from openpyxl.worksheet._reader import FORMULA_TAG, ROW_TAG, VALUE_TAG, WorkSheetParser
from openpyxl.xml.constants import ARC_STYLE, SHARED_STRINGS, SHEET_MAIN_NS
from openpyxl.xml.functions import fromstring

# XML nodes (elements and attributes) kept outside rows and strings, about 600 B each at worst.
# One budget for the workbook: both views of a sheet are open at once.
MAX_KEPT_NODES = 400_000
# A unit is one worksheet row or one shared string: it is freed once read.
MAX_UNIT_NODES = 200_000
# Bytes of one unit, and of everything outside the units of a part.
MAX_UNIT_BYTES = 16 * 1024 * 1024
# The parsers keep every element and attribute name they meet.
MAX_DISTINCT_NAMES = 5_000
# Memory of the shared strings and of the text written into the cells themselves.
MAX_KEPT_TEXT_BYTES = 192 * 1024 * 1024
# Characters of every cell's text, a string counted for each cell that shows it.
MAX_SHOWN_CHARACTERS = 256 * 1024 * 1024
MAX_SHARED_FORMULA_LENGTH = 8_192
MAX_SHARED_FORMULA_CHARACTERS = 1_048_576
# Rows read from all sheets, the gaps between numbered rows included.
MAX_SHEET_ROWS = 1_048_576

_READ_CHUNK = 64 * 1024
_MAIN = f"{{{SHEET_MAIN_NS}}}"
_STRING_TAG = f"{_MAIN}si"
_POINTER_BYTES = 8


class WorkbookLimitError(Exception):
    """The workbook would need more memory or work than one audit may use."""


@dataclass(frozen=True, slots=True)
class LedgerSheet:
    title: str
    visible: bool
    part: str


class LedgerWorkbook:
    """The worksheets of an .xlsx file, in workbook order. Use as a context manager."""

    def __init__(self, content: bytes) -> None:
        self._kept_text_bytes = 0
        self._shown_characters = 0
        self._shared_formula_characters = 0
        self._rows_read = 0
        # External links hold cached copies of other workbooks, which an audit never reads.
        reader = ExcelReader(io.BytesIO(content), read_only=True, keep_links=False)
        self._archive = _GuardedArchive(reader.archive)
        reader.archive = self._archive
        try:
            reader.read_manifest()
            self._strings = self._read_shared_strings(reader.package)
            reader.read_workbook()
            self._epoch = reader.wb.epoch
            self._date_styles, self._timedelta_styles = self._read_date_styles()
            self.sheets = list(_worksheets(reader))
        except BaseException:
            self._archive.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._archive.close()

    def rows(self, sheet: LedgerSheet, *, cached: bool) -> Iterator[Sequence[object]]:
        """The sheet's rows from row 1, an empty one for each gap, padded to their last cell.

        A formula cell reads as its formula, or with `cached` as the result saved with it: None
        when there is none, "" when the result is an empty string.

        Cells may come in any order. Raises ValueError for a value that has no place of its own
        (a row numbered backwards, a cell written twice): left out, it would escape the audit.
        """
        expected = 1
        with self._archive.open(sheet.part, unit=ROW_TAG) as source:
            for number, cells in _SheetParser(source, self, cached=cached).rows():
                while expected < number:
                    self._count_row(cached=cached)
                    expected += 1
                    yield ()
                self._count_row(cached=cached)
                if number == expected:
                    expected += 1
                    yield _padded(cells)
                elif any(cell["value"] is not None for cell in cells):
                    raise ValueError(f"row {number} is out of order")

    def keep_text(self, text: str) -> None:
        """Account for a string that a cell keeps for the rest of the audit."""
        self._kept_text_bytes += sys.getsizeof(text) + _POINTER_BYTES
        if self._kept_text_bytes > MAX_KEPT_TEXT_BYTES:
            raise WorkbookLimitError("text kept")

    def show_text(self, text: str) -> None:
        """Account for the time a cell's text costs, wherever the string itself is kept."""
        self._shown_characters += len(text)
        if self._shown_characters > MAX_SHOWN_CHARACTERS:
            raise WorkbookLimitError("text shown")

    def share_formula(self, text: str) -> None:
        """Account for a formula that other cells repeat; it is kept split into its tokens."""
        self._shared_formula_characters += len(text)
        if (
            len(text) > MAX_SHARED_FORMULA_LENGTH
            or self._shared_formula_characters > MAX_SHARED_FORMULA_CHARACTERS
        ):
            raise WorkbookLimitError("shared formulas")

    def _count_row(self, *, cached: bool) -> None:
        # Both views read the same rows, so one of them is counted.
        if not cached:
            self._rows_read += 1
            if self._rows_read > MAX_SHEET_ROWS:
                raise WorkbookLimitError("rows")

    def _read_shared_strings(self, package: Any) -> list[str]:
        """openpyxl's `read_string_table`, except that a string's XML is dropped once read."""
        part = package.find(SHARED_STRINGS)
        strings: list[str] = []
        if part is None:
            return strings
        with self._archive.open(part.PartName[1:], unit=_STRING_TAG) as source:
            events = iterparse(source, events=("start", "end"))  # noqa: S314 - see _GuardedPart
            _, root = next(events)
            for event, element in events:
                if event == "end" and element.tag == _STRING_TAG:
                    text = Text.from_tree(element).content.replace("x005F_", "")
                    root.clear()
                    self.keep_text(text)
                    strings.append(text)
        return strings

    def _read_date_styles(self) -> tuple[set[int], set[int]]:
        """The cell styles whose number format makes a number a date, or a duration."""
        dates: set[int] = set()
        durations: set[int] = set()
        try:
            root = fromstring(self._archive.read(ARC_STYLE))
        except KeyError:  # a workbook may have no styles
            return dates, durations
        codes = {
            int(number_format.get("numFmtId")): number_format.get("formatCode")
            for number_format in root.iterfind(f"{_MAIN}numFmts/{_MAIN}numFmt")
        }
        is_date, is_duration = cache(is_date_format), cache(is_timedelta_format)
        for style, xf in enumerate(root.iterfind(f"{_MAIN}cellXfs/{_MAIN}xf")):
            format_id = int(xf.get("numFmtId", 0))
            code = codes[format_id] if format_id in codes else builtin_format_code(format_id)
            if is_date(code):
                dates.add(style)
            if is_duration(code):
                durations.add(style)
        return dates, durations


def _worksheets(reader: ExcelReader) -> Iterator[LedgerSheet]:
    """Chart sheets and missing parts are left out, and a part listed twice is read once."""
    seen: set[str] = set()
    for sheet, relationship in reader.parser.find_sheets():
        part = relationship.target
        if part in seen or part not in reader.valid_files or "chartsheet" in relationship.Type:
            continue
        seen.add(part)
        yield LedgerSheet(title=sheet.name, visible=sheet.state == "visible", part=part)


def _padded(cells: list[dict[str, Any]]) -> Sequence[object]:
    if not cells:
        return ()
    # openpyxl reads no column past ZZZ (18,278), so the width is bounded.
    values: list[object] = [None] * max(cell["column"] for cell in cells)
    for cell in cells:
        if cell["value"] is None:
            continue
        index = cell["column"] - 1
        if values[index] is not None:
            raise ValueError(f"column {cell['column']} of row {cell['row']} is written twice")
        values[index] = cell["value"]
    return values


class _SheetParser(WorkSheetParser):  # type: ignore[misc]  # openpyxl ships no types
    """openpyxl's cell parser over the rows only: nothing else in a sheet is interpreted."""

    def __init__(self, source: "_GuardedPart", workbook: LedgerWorkbook, *, cached: bool) -> None:
        super().__init__(
            source,
            workbook._strings,
            data_only=cached,
            epoch=workbook._epoch,
            date_formats=workbook._date_styles,
            timedelta_formats=workbook._timedelta_styles,
        )
        self.workbook = workbook

    def rows(self) -> Iterator[tuple[int, list[dict[str, Any]]]]:
        for _, element in iterparse(self.source):  # noqa: S314 - see _GuardedPart
            if element.tag == ROW_TAG:
                row = self.parse_row(element)
                element.clear()
                self.row_dimensions.clear()
                yield row

    def parse_cell(self, element: Element) -> dict[str, Any]:
        cell: dict[str, Any] = super().parse_cell(element)
        value, kind = cell["value"], element.get("t")
        if isinstance(value, str):
            self.workbook.show_text(value)
            # Shared strings are counted once, when they are read. A formula's text matters only
            # if the audit keeps it, which the engine decides once it has seen the result.
            if kind != "s" and (element.find(FORMULA_TAG) is not None) == self.data_only:
                self.workbook.keep_text(value)
        elif (
            self.data_only
            and value is None
            and kind == "str"
            and element.find(FORMULA_TAG) is not None
            and element.find(VALUE_TAG) is not None
        ):
            # Excel saves `=IF(A2>0,A2,"")` returning "" as `<c t="str"><f>...</f><v></v></c>`,
            # which openpyxl reads as no saved result at all.
            cell["value"] = ""
        return cell

    def parse_formula(self, element: Element) -> Any:
        formula = element.find(FORMULA_TAG)
        if formula is not None and formula.get("t") == "shared" and formula.text:
            self.workbook.share_formula(formula.text)
        return super().parse_formula(element)


class _GuardedArchive:
    """The `ZipFile` calls openpyxl makes, with every part read through `_GuardedPart`."""

    def __init__(self, archive: zipfile.ZipFile) -> None:
        self._archive = archive
        # Of the parts open now and of those read whole.
        self.kept_nodes = 0

    def namelist(self) -> list[str]:
        return self._archive.namelist()

    def open(self, name: str, *, unit: str | None = None) -> "_GuardedPart":
        return _GuardedPart(self._archive.open(name), self, unit=unit)

    def read(self, name: str) -> bytes:
        with self.open(name) as part:
            content = part.read()
        # The caller turns the part into objects that live as long as the workbook.
        self.kept_nodes += part.kept_nodes
        return content

    def close(self) -> None:
        self._archive.close()


class _GuardedPart:
    """A readable XML part that follows its own markup and stops at the limits.

    The bytes are parsed here before they are handed out, so the caller never holds more than
    one chunk past a limit. The parser is the one ElementTree uses (expat), so both see the same
    markup. A document type declaration, which OOXML forbids, is refused: no entity is declared,
    so none can expand, and the callers' stdlib parsers are safe on these parts.
    """

    def __init__(self, source: Any, archive: _GuardedArchive, *, unit: str | None) -> None:
        self.kept_nodes = 0
        self._archive = archive
        self._source = source
        self._unit = unit and unit[1:]  # expat reports `{ns}tag` as `ns}tag`
        self._unit_depth = 0
        self._unit_nodes = 0
        self._unit_start = 0
        self._bytes_read = 0
        self._bytes_in_units = 0
        self._names: set[str] = set()
        self._parser = expat.ParserCreate(namespace_separator="}")
        self._parser.ordered_attributes = True
        self._parser.StartElementHandler = self._start
        self._parser.EndElementHandler = self._end
        self._parser.StartDoctypeDeclHandler = self._doctype

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._source.close()
        self._archive.kept_nodes -= self.kept_nodes

    def read(self, size: int = -1) -> bytes:
        if size >= 0:
            return self._next(size)
        return b"".join(iter(lambda: self._next(_READ_CHUNK), b""))

    def _next(self, size: int) -> bytes:
        chunk: bytes = self._source.read(size)
        self._bytes_read += len(chunk)
        # An empty chunk is the end of the part. Expat puts off what follows a long token until it
        # has more input or knows there is none; the caller's parser is told, so this one is too.
        self._parser.Parse(chunk, not chunk)
        unit_bytes = self._bytes_read - self._unit_start if self._unit_depth else 0
        if (
            self._archive.kept_nodes > MAX_KEPT_NODES
            or self._unit_nodes > MAX_UNIT_NODES
            or unit_bytes > MAX_UNIT_BYTES
            or self._bytes_read - self._bytes_in_units - unit_bytes > MAX_UNIT_BYTES
            or len(self._names) > MAX_DISTINCT_NAMES
        ):
            raise WorkbookLimitError("XML kept")
        return chunk

    def _start(self, name: str, attributes: list[str]) -> None:
        self._names.add(name)
        self._names.update(attributes[::2])
        if name == self._unit:
            if self._unit_depth == 0:
                self._unit_start = self._parser.CurrentByteIndex
                self._unit_nodes = 0
            self._unit_depth += 1
        nodes = 1 + len(attributes) // 2
        if self._unit_depth:
            self._unit_nodes += nodes
        else:
            self.kept_nodes += nodes
            self._archive.kept_nodes += nodes

    def _end(self, name: str) -> None:
        if name == self._unit:
            self._unit_depth -= 1
            if self._unit_depth == 0:
                self._bytes_in_units += self._parser.CurrentByteIndex - self._unit_start

    def _doctype(self, *_: object) -> None:
        raise WorkbookLimitError("document type declaration")
