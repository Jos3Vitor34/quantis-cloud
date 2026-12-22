"""Bounded workbook reads: what one .xlsx may keep in memory or make the audit compute.

Every case goes through `audit_spreadsheet`. The limits are lowered per test so each boundary is
checked on both sides with a small file; `test_the_limits_*` pins the real values.
"""

import io
import tracemalloc
import zipfile
from collections.abc import Callable

import pytest

from app.services import workbook_guard
from app.services.statistical_engine import (
    UNREADABLE_MESSAGE,
    WORKBOOK_LIMIT_MESSAGE,
    AuditOutcome,
    SpreadsheetAuditError,
    audit_spreadsheet,
)

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
NAMESPACES = f'xmlns="{MAIN}" xmlns:r="{RELATIONSHIPS}"'
MIB = 1024 * 1024

ROWS = (
    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
    '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>10</v></c></row>'
    '<row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><v>20</v></c></row>'
)
STRINGS = "<si><t>vendor</t></si><si><t>amount</t></si><si><t>Acme</t></si><si><t>Globex</t></si>"
STYLES = "<cellXfs><xf/></cellXfs>"


def workbook(
    rows: str = ROWS,
    *,
    strings: str = STRINGS,
    styles: str = STYLES,
    names: str = "",
    before: str = "",
    after: str = "",
    prolog: str = "",
    sheets: int = 1,
) -> bytes:
    """A minimal .xlsx from raw XML; `sheets` entries all point at the one worksheet part."""
    types = "".join(
        f'<Override PartName="/xl/{part}.xml" ContentType="{CONTENT_TYPE}.{kind}+xml"/>'
        for part, kind in (
            ("workbook", "sheet.main"),
            ("styles", "styles"),
            ("sharedStrings", "sharedStrings"),
        )
    )
    entries = "".join(
        f'<sheet name="S{n}" sheetId="{n}" r:id="rId1"/>' for n in range(1, sheets + 1)
    )
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{PACKAGE}/content-types">'
        f'<Default Extension="xml" ContentType="application/xml"/>{types}</Types>',
        "xl/workbook.xml": f"<workbook {NAMESPACES}><sheets>{entries}</sheets>{names}</workbook>",
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PACKAGE}/relationships">'
        f'<Relationship Id="rId1" Type="{RELATIONSHIPS}/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/styles.xml": f"<styleSheet {NAMESPACES}>{styles}</styleSheet>",
        "xl/sharedStrings.xml": f"<sst {NAMESPACES}>{strings}</sst>",
        "xl/worksheets/sheet1.xml": f"{prolog}<worksheet {NAMESPACES}>{before}"
        f"<sheetData>{rows}</sheetData>{after}</worksheet>",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, xml in parts.items():
            archive.writestr(name, xml)
    return buffer.getvalue()


def audit(content: bytes, *, max_columns: int = 100) -> AuditOutcome:
    return audit_spreadsheet(
        content, "XLSX", max_rows=100_000, is_demo=False, max_columns=max_columns
    )


def assert_refused(content: bytes, message: str = WORKBOOK_LIMIT_MESSAGE) -> None:
    with pytest.raises(SpreadsheetAuditError) as caught:
        audit(content)
    assert str(caught.value) == message


@pytest.fixture
def limit(monkeypatch: pytest.MonkeyPatch) -> Callable[[str, int], None]:
    def lower(name: str, value: int) -> None:
        assert value < getattr(workbook_guard, name)
        monkeypatch.setattr(workbook_guard, name, value)

    return lower


def test_an_ordinary_workbook_is_audited() -> None:
    outcome = audit(workbook())

    assert (outcome.row_count, outcome.column_count) == (2, 2)
    assert outcome.metadata_summary.sheet_name == "S1"
    assert outcome.metadata_summary.columns[1].mean == 15


def test_the_refusal_says_what_to_do_next() -> None:
    assert WORKBOOK_LIMIT_MESSAGE == (
        "The workbook holds more text, formulas or formatting than can be audited. Save only "
        "the ledger sheet as a new .xlsx or .csv file and upload that."
    )


def test_the_limits_the_audit_runs_with() -> None:
    assert workbook_guard.MAX_KEPT_NODES == 400_000
    assert workbook_guard.MAX_UNIT_NODES == 200_000  # a full 16,384-column row needs ~100,000
    assert workbook_guard.MAX_UNIT_BYTES == 16 * MIB
    assert workbook_guard.MAX_DISTINCT_NAMES == 5_000
    assert workbook_guard.MAX_KEPT_TEXT_BYTES == 192 * MIB
    assert workbook_guard.MAX_SHOWN_CHARACTERS == 256 * MIB
    assert workbook_guard.MAX_SHARED_FORMULA_LENGTH == 8_192  # Excel's own formula limit
    assert workbook_guard.MAX_SHARED_FORMULA_CHARACTERS == 1_048_576
    assert workbook_guard.MAX_SHEET_ROWS == 1_048_576  # Excel's own row limit


def test_dates_are_recognised_by_the_format_of_their_style() -> None:
    styles = (
        '<numFmts><numFmt numFmtId="170" formatCode="yyyy\\-mm\\-dd"/>'
        '<numFmt numFmtId="171" formatCode="0.000"/></numFmts>'
        '<cellXfs><xf/><xf numFmtId="14"/><xf numFmtId="170"/><xf numFmtId="171"/></cellXfs>'
    )
    cells = "".join(f'<c s="{style}"><v>46000</v></c>' for style in range(4))
    header = "".join(f'<c t="str"><v>h{style}</v></c>' for style in range(4))

    columns = audit(
        workbook(f"<row>{header}</row><row>{cells}</row>", styles=styles)
    ).metadata_summary.columns

    assert [column.inferred_type for column in columns] == [
        "NUMERIC",
        "DATETIME",
        "DATETIME",
        "NUMERIC",
    ]


def test_formatting_an_audit_does_not_use_cannot_make_a_workbook_unreadable() -> None:
    # openpyxl refuses an empty <fill/>, which some exporters write.
    styles = (
        f'<fills><fill/></fills>{STYLES}<cellStyles><cellStyle name="n" xfId="9"/></cellStyles>'
    )

    assert audit(workbook(styles=styles)).row_count == 2


# --- XML that stays in memory -------------------------------------------------------------------


@pytest.mark.parametrize(
    "part",
    [
        lambda n: workbook(styles=f"<cellXfs>{'<xf/>' * n}</cellXfs>"),
        lambda n: workbook(
            names=f"<definedNames>{'<definedName name="n">A1</definedName>' * n}</definedNames>"
        ),
        lambda n: workbook(before="<x/>" * n),
        lambda n: workbook(after="<x/>" * n),
        lambda n: workbook(after=f"<x {' '.join(f'a{i}=""' for i in range(n))}/>"),
    ],
    ids=["styles", "defined-names", "before-the-rows", "after-the-rows", "attributes"],
)
def test_xml_outside_the_rows_is_limited(
    limit: Callable[[str, int], None], part: Callable[[int], bytes]
) -> None:
    content, refused = part(100), part(2_000)
    limit("MAX_KEPT_NODES", 1_000)

    assert audit(content).row_count == 2
    assert_refused(refused)


def test_xml_kept_by_different_parts_adds_up(limit: Callable[[str, int], None]) -> None:
    limit("MAX_KEPT_NODES", 1_000)
    styles = f"<cellXfs>{'<xf/>' * 600}</cellXfs>"

    assert audit(workbook(styles=styles)).row_count == 2
    assert audit(workbook(after="<x/>" * 600)).row_count == 2
    assert_refused(workbook(styles=styles, after="<x/>" * 600))


def test_xml_held_by_both_views_of_a_sheet_adds_up(limit: Callable[[str, int], None]) -> None:
    # With formulas the sheet is read twice side by side, so what precedes the rows is held twice.
    limit("MAX_KEPT_NODES", 1_000)
    formula = f"{ROWS}<row><c><f>1+1</f><v>2</v></c></row>"

    assert audit(workbook(before="<x/>" * 600)).row_count == 2
    assert audit(workbook(formula, before="<x/>" * 400)).row_count == 3
    assert_refused(workbook(formula, before="<x/>" * 600))


def test_xml_after_the_rows_is_held_by_one_view_at_a_time(
    limit: Callable[[str, int], None],
) -> None:
    # Merged cells, hyperlinks and validations live there: formulas must not halve their limit.
    # The rows outsize a read chunk, so neither view meets the end of the sheet early.
    limit("MAX_KEPT_NODES", 1_000)
    rows = "".join(f"<row><c><f>{n}+1</f><v>{n}</v></c></row>" for n in range(3_000))

    assert audit(workbook(rows, after="<x/>" * 900)).row_count == 2_999


@pytest.mark.parametrize(
    "part",
    [
        lambda xml: workbook(after=xml),
        lambda xml: workbook(strings=f"{STRINGS}<si/>{xml}"),
        lambda xml: workbook(styles=f"{STYLES}{xml}"),
    ],
    ids=["sheet", "shared-strings", "styles"],
)
def test_xml_the_parser_puts_off_to_the_end_of_the_part_is_limited(
    limit: Callable[[str, int], None], part: Callable[[str], bytes]
) -> None:
    # After a long token expat waits for more input before it parses on, and only the end of the
    # document makes it catch up. ElementTree builds all of that at once.
    limit("MAX_KEPT_NODES", 1_000)
    long_token = f'<x a="{"a" * 200_000}"/>'

    assert audit(part(f"{long_token}{'<x/>' * 900}")).row_count == 2
    assert_refused(part(f"{long_token}{'<x/>' * 5_000}"))


def test_rows_do_not_count_as_kept_xml(limit: Callable[[str, int], None]) -> None:
    limit("MAX_KEPT_NODES", 200)
    rows = "".join(f"<row><c><v>{n}</v></c><c><v>{n}</v></c></row>" for n in range(1_000))

    assert audit(workbook(rows)).row_count == 999


def test_one_row_is_limited(limit: Callable[[str, int], None]) -> None:
    limit("MAX_UNIT_NODES", 1_000)
    first = "<row><c><v>1</v></c></row>"

    assert audit(workbook(f"{first}<row>{'<c/>' * 900}<c><v>1</v></c></row>"), max_columns=901)
    assert_refused(workbook(f"{first}<row><c><v>1</v></c>{'<c/>' * 1_000}</row>"))


def test_a_row_in_another_namespace_is_kept_xml(limit: Callable[[str, int], None]) -> None:
    # openpyxl frees only the rows of the main namespace; a look-alike would stay in memory.
    limit("MAX_KEPT_NODES", 1_000)

    assert_refused(workbook(f'{ROWS}<x:row xmlns:x="urn:x">{"<x:c/>" * 1_000}</x:row>'))


def test_one_shared_string_is_limited(limit: Callable[[str, int], None]) -> None:
    limit("MAX_UNIT_NODES", 1_000)

    assert audit(workbook(strings=f"{STRINGS}<si>{'<r/>' * 900}</si>")).row_count == 2
    assert_refused(workbook(strings=f"{STRINGS}<si>{'<r/>' * 1_000}</si>"))


@pytest.mark.parametrize(
    "part",
    [
        lambda n: workbook(f'{ROWS}<row><c t="inlineStr"><is><t>{"a" * n}</t></is></c></row>'),
        lambda n: workbook(strings=f"{STRINGS}<si><t>{'a' * n}</t></si>"),
        lambda n: workbook(after=f"<x>{'a' * n}</x>"),
        lambda n: workbook(styles=f"{STYLES}<x>{'a' * n}</x>"),
    ],
    ids=["row", "shared-string", "after-the-rows", "styles"],
)
def test_the_bytes_read_at_once_are_limited(
    limit: Callable[[str, int], None], part: Callable[[int], bytes]
) -> None:
    limit("MAX_UNIT_BYTES", 100_000)

    assert audit(part(90_000)).row_count >= 2
    assert_refused(part(200_000))


@pytest.mark.parametrize("kind", ["elements", "attributes"])
def test_distinct_names_are_limited(limit: Callable[[str, int], None], kind: str) -> None:
    limit("MAX_DISTINCT_NAMES", 500)

    def content(count: int) -> bytes:
        cells = (f"<n{i}/>" if kind == "elements" else f'<c n{i}=""/>' for i in range(count))
        return workbook(ROWS + "".join(f"<row>{cell}</row>" for cell in cells))

    assert audit(content(400)).row_count == 2
    assert_refused(content(600))


def test_a_document_type_declaration_is_refused() -> None:
    assert_refused(workbook(prolog='<!DOCTYPE worksheet [<!ENTITY e "x">]>'))


def test_row_attributes_are_not_kept() -> None:
    attributes = " ".join(f'a{i}="{i}"' for i in range(1_000))
    content = workbook(f"<row {attributes}><c><v>1</v></c></row>" * 300)

    tracemalloc.start()
    try:
        audit(content)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert peak < 4 * MIB  # over 20 MiB when every row's attributes stayed


# --- Text ---------------------------------------------------------------------------------------


def test_shared_strings_are_limited(limit: Callable[[str, int], None]) -> None:
    limit("MAX_KEPT_TEXT_BYTES", 100_000)

    assert audit(workbook(strings=f"{STRINGS}<si><t>{'a' * 90_000}</t></si>")).row_count == 2
    assert_refused(workbook(strings=f"{STRINGS}<si><t>{'a' * 100_000}</t></si>"))
    # Python stores the whole string at the width of its widest character.
    assert_refused(workbook(strings=f"{STRINGS}<si><t>{'a' * 30_000}\U0001f4b0</t></si>"))


def test_many_tiny_shared_strings_count_what_they_cost(limit: Callable[[str, int], None]) -> None:
    limit("MAX_KEPT_TEXT_BYTES", 100_000)

    assert_refused(workbook(strings=STRINGS + "<si/>" * 5_000))


@pytest.mark.parametrize(
    "cell",
    [
        '<c t="inlineStr"><is><t>{}</t></is></c>',
        '<c t="str"><v>{}</v></c>',
        '<c t="str"><f>A1</f><v>{}</v></c>',
        "<c><f>{}</f></c>",  # no saved result: the formula text itself is audited
        "<c><f>HYPERLINK({})</f><v>1</v></c>",  # dangerous: the formula text is a finding
    ],
    ids=["inline", "plain", "formula-result", "formula-without-result", "dangerous-formula"],
)
def test_text_written_into_the_cells_is_limited(
    limit: Callable[[str, int], None], cell: str
) -> None:
    limit("MAX_KEPT_TEXT_BYTES", 100_000)

    def content(rows: int) -> bytes:
        return workbook(
            ROWS + "".join(f"<row>{cell.format(f'{n}' + 'A' * 900)}</row>" for n in range(rows))
        )

    assert audit(content(50)).row_count == 52
    assert_refused(content(150))


def test_benign_formulas_with_a_saved_result_do_not_count_as_kept_text(
    limit: Callable[[str, int], None],
) -> None:
    limit("MAX_KEPT_TEXT_BYTES", 50_000)
    rows = "".join(f"<row><c><f>{n}{'+A1' * 100}</f><v>{n}</v></c></row>" for n in range(500))

    assert audit(workbook(ROWS + rows)).row_count == 502


@pytest.mark.parametrize("prefix", ["=", " "], ids=["starts-with-equals", "padded"])
def test_a_string_shown_in_many_cells_is_not_copied_per_cell(prefix: str) -> None:
    strings = f'{STRINGS}<si><t xml:space="preserve">{prefix}{"Ab" * 10_000}</t></si>'
    content = workbook(
        ROWS + '<row><c t="s"><v>4</v></c><c><v>1</v></c></row>' * 1_000, strings=strings
    )

    tracemalloc.start()
    try:
        outcome = audit(content)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert outcome.row_count == 1_002
    assert peak < 4 * MIB  # 20 MiB per copy when each cell had its own


def test_the_text_shown_by_all_cells_is_limited(limit: Callable[[str, int], None]) -> None:
    # Reading, trimming and classifying a string costs time for every cell that shows it.
    limit("MAX_SHOWN_CHARACTERS", 100_000)
    strings = f"{STRINGS}<si><t>{'a' * 1_000}</t></si>"
    row = '<row><c t="s"><v>4</v></c></row>'

    assert audit(workbook(ROWS + row * 90, strings=strings)).row_count == 92
    assert_refused(workbook(ROWS + row * 110, strings=strings))


# --- Shared formulas ----------------------------------------------------------------------------


def shared_formula(index: int, text: str, dependents: int = 0) -> str:
    master = f'<row><c r="A9"><f t="shared" si="{index}">{text}</f><v>1</v></c></row>'
    follower = f'<row><c><f t="shared" si="{index}"/><v>1</v></c></row>'
    return master + follower * dependents


def test_one_shared_formula_is_limited(limit: Callable[[str, int], None]) -> None:
    limit("MAX_SHARED_FORMULA_LENGTH", 100)

    assert audit(workbook(ROWS + shared_formula(0, "1" * 100, 2))).row_count == 5
    assert_refused(workbook(ROWS + shared_formula(0, "1" * 101)))


def test_all_shared_formulas_together_are_limited(limit: Callable[[str, int], None]) -> None:
    limit("MAX_SHARED_FORMULA_CHARACTERS", 1_000)

    def content(count: int) -> bytes:
        return workbook(ROWS + "".join(shared_formula(n, "1" * 100) for n in range(count)))

    assert audit(content(10)).row_count == 12
    assert_refused(content(11))


def test_the_text_shared_formulas_expand_to_is_limited(limit: Callable[[str, int], None]) -> None:
    limit("MAX_SHOWN_CHARACTERS", 10_000)

    assert audit(workbook(ROWS + shared_formula(0, "1" * 99, 80))).row_count == 83
    assert_refused(workbook(ROWS + shared_formula(0, "1" * 99, 120)))


# --- Cells and rows out of order ----------------------------------------------------------------

HEADER = '<row r="1"><c r="A1" t="str"><v>vendor</v></c><c r="B1" t="str"><v>amount</v></c></row>'
DANGEROUS = '<f>HYPERLINK("http://evil.test")</f><v>1</v>'


def test_cells_written_out_of_order_are_all_audited() -> None:
    row = f'<row r="2"><c r="B2">{DANGEROUS}</c><c r="A2" t="str"><v>Acme</v></c></row>'

    outcome = audit(workbook(HEADER + row))

    assert (outcome.row_count, outcome.column_count) == (1, 2)
    assert [
        (finding.anomaly_type, finding.row_index, finding.column_name)
        for finding in outcome.anomalies
    ] == [("FORMULA_INJECTION", 1, "amount")]


def test_a_blank_repeat_of_a_cell_does_not_hide_its_value() -> None:
    row = f'<row r="2"><c r="A2" t="str"><v>Acme</v></c><c r="B2">{DANGEROUS}</c><c r="B2"/></row>'

    assert [finding.anomaly_type for finding in audit(workbook(HEADER + row)).anomalies] == [
        "FORMULA_INJECTION"
    ]


@pytest.mark.parametrize(
    "rows",
    [
        f'<row r="2"><c r="A2">{DANGEROUS}</c><c r="A2"><v>10</v></c></row>',
        f'<row r="2"><c r="A2"><v>10</v></c><c r="A2">{DANGEROUS}</c></row>',
        f'<row r="3"><c r="A3"><v>10</v></c></row><row r="2"><c r="A2">{DANGEROUS}</c></row>',
        f'<row r="2"><c r="A2"><v>10</v></c></row><row r="2"><c r="B2">{DANGEROUS}</c></row>',
        f'<row r="0"><c>{DANGEROUS}</c></row>',
    ],
    ids=["cell-hidden-by-a-later-one", "cell-repeated", "row-backwards", "row-repeated", "row-0"],
)
def test_a_value_with_no_place_of_its_own_makes_the_workbook_unreadable(rows: str) -> None:
    # Leaving the value out would hide it, a dangerous formula included, from the audit.
    assert_refused(workbook(HEADER + rows), UNREADABLE_MESSAGE)


# --- Rows and sheets ----------------------------------------------------------------------------


def test_the_rows_read_are_limited_even_when_none_reaches_the_audit(
    limit: Callable[[str, int], None],
) -> None:
    # Rows numbered backwards are skipped, so the audit's own row cap never sees them.
    limit("MAX_SHEET_ROWS", 1_000)

    assert audit(workbook(ROWS + '<row r="1"/>' * 900)).row_count == 2
    assert_refused(workbook(ROWS + '<row r="1"/>' * 1_000))


def test_the_blank_rows_of_a_gap_count_as_rows_read(limit: Callable[[str, int], None]) -> None:
    limit("MAX_SHEET_ROWS", 1_000)

    assert audit(workbook(ROWS + '<row r="1000"/>')).row_count == 2
    assert_refused(workbook(ROWS + '<row r="1001"/>'))


def test_a_worksheet_listed_many_times_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    reads: list[str] = []
    read = workbook_guard.LedgerWorkbook.rows

    def counted(
        self: workbook_guard.LedgerWorkbook, sheet: workbook_guard.LedgerSheet, *, cached: bool
    ) -> object:
        reads.append(sheet.title)
        return read(self, sheet, cached=cached)

    monkeypatch.setattr(workbook_guard.LedgerWorkbook, "rows", counted)

    with pytest.raises(SpreadsheetAuditError, match="no visible worksheet with data"):
        audit(workbook('<row r="5"/>', sheets=50))

    assert reads == ["S1"]
