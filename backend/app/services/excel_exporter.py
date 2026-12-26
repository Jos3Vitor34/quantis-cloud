"""Highlighted multi-sheet Excel audit workbook (feature 003, US2).

`build_highlighted_audit_workbook` writes three sheets with openpyxl's write-only mode, so a
100,000-row grid streams to the archive instead of being held as cell objects:

1. `Executive KPI Dashboard`: audit metadata, severity and class counts, Benford results, and the
   executive report (the cached one, else the deterministic fallback).
2. `Highlighted Audited Data`: the source grid re-read with the audit engine's own loaders, blank
   rows left out. Its rows are matched to the findings by the job's `row_index_basis`: by their
   number in the source sheet, or by position for jobs from before that number was kept. Flagged
   cells get the fill and border of their highest severity and one comment listing every finding
   on them; row findings (duplicates) tint the whole row and are noted on its first cell; column
   findings (Benford) are noted on the header.
3. `Anomaly Findings Log`: the persisted findings in report order, frozen header, auto-filter.

No cell is ever written as a formula: text that a spreadsheet would run (`=`, `+`, `-`, `@`, per
feature 002's rules) is written as `'`-prefixed text with `data_type = "s"`.

`export_audit_workbook_for_user` serves the endpoint: tenant lookup (404), completion guard
(409), the cached workbook under `export_key(job_id)`, else a new build inside the audit worker
slot, off the event loop.
"""

import asyncio
import io
import logging
import math
import re
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any, NamedTuple, cast

from fastapi import status
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ERROR_CODES, ILLEGAL_CHARACTERS_RE
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet._write_only import WriteOnlyWorksheet
from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode
from app.models import Anomaly, AuditJob, User
from app.models.anomaly import AnomalySeverity
from app.models.audit_job import AuditFileFormat, AuditRowIndexBasis
from app.schemas.audit import AuditMetadataSummary, ExecutiveReportResponse
from app.services import audit_service, demo_seed
from app.services.executive_report_service import (
    ANOMALY_TYPES,
    JOB_NOT_COMPLETED_DETAIL,
    SEVERITIES,
    ReportContext,
    ReportFinding,
    build_deterministic_fallback_report,
    cached_report,
    compute_financial_exposure,
    metadata_summary_of,
)
from app.services.file_validator import (
    MAX_PHYSICAL_ROWS_STANDARD,
    neutralize_formula_value,
    sanitize_headers,
)
from app.services.statistical_engine import SpreadsheetAuditError, _load_csv, _load_xlsx
from app.services.storage_service import (
    StorageProvider,
    export_key,
    storage_unavailable,
    upload_key,
)

logger = logging.getLogger(__name__)

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DASHBOARD_SHEET = "Executive KPI Dashboard"
DATA_SHEET = "Highlighted Audited Data"
FINDINGS_SHEET = "Anomaly Findings Log"
COMMENT_AUTHOR = "Quantis Cloud Audit Engine"
FINDINGS_HEADERS = (
    "Rank",
    "Severity",
    "Anomaly Type",
    "Row Index",
    "Column Name",
    "Observed Value",
    "Expected / Threshold",
)
SOURCE_UNAVAILABLE_NOTICE = (
    "The source spreadsheet is no longer available, so the dataset grid could not be rebuilt. "
    "The dashboard and the findings log are complete."
)
EXPORT_FILENAME_SUFFIX = "_audit_report.xlsx"
DEFAULT_EXPORT_STEM = "spreadsheet"
MAX_EXPORT_STEM_LENGTH = 120


class SeverityStyle(NamedTuple):
    fill: str
    border: str


SEVERITY_STYLES: dict[AnomalySeverity, SeverityStyle] = {
    "CRITICAL": SeverityStyle("FEE2E2", "DC2626"),
    "HIGH": SeverityStyle("FFEDD5", "EA580C"),
    "MEDIUM": SeverityStyle("FEF9C3", "CA8A04"),
    "LOW": SeverityStyle("E0F2FE", "0284C7"),
}
BANNER_COLOR = "0F172A"
HEADER_COLOR = "1E293B"
WHITE = "FFFFFF"

# Excel holds at most 32,767 characters per cell; one is kept free for the `'` prefix.
_MAX_CELL_CHARS = 32_766
# Plain CSV decimals become numbers. Leading zeros (codes such as 007), grouped or currency text,
# and integers over 11 digits (account numbers, which Excel's General format would show as
# 1.23457E+11) stay text.
_PLAIN_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,10})(?:\.\d{1,15})?")
# Text that openpyxl would otherwise store as an Excel error value.
_ERROR_LITERALS = frozenset(ERROR_CODES)


@dataclass(frozen=True, slots=True)
class ExportContext:
    """Everything the workbook is built from; plain data, so it can cross into a worker thread."""

    job_id: uuid.UUID
    filename: str
    file_format: AuditFileFormat
    row_count: int
    column_count: int
    completed_at: datetime | None
    summary: AuditMetadataSummary
    findings: Sequence[ReportFinding]
    row_index_basis: AuditRowIndexBasis  # what the findings' `row_index` counts
    executive_report: ExecutiveReportResponse
    # The standard tier's caps (the demo caps never exceed them). The audit already enforced the
    # job's own caps; re-reading within them keeps the engine's trimming of padded XLSX rows.
    max_rows: int = 100_000
    max_columns: int = 100


# --- Styles ------------------------------------------------------------------------------------


def _solid(color: str) -> PatternFill:
    return PatternFill(fill_type="solid", fgColor=color)


def _box(color: str, weight: str = "thin") -> Border:
    side = Side(style=weight, color=color)
    return Border(left=side, right=side, top=side, bottom=side)


_FILLS = {severity: _solid(style.fill) for severity, style in SEVERITY_STYLES.items()}
_BORDERS = {severity: _box(style.border) for severity, style in SEVERITY_STYLES.items()}
_HEADER_BORDERS = {
    severity: _box(style.border, "medium") for severity, style in SEVERITY_STYLES.items()
}
_HEADER_FILL = _solid(HEADER_COLOR)
_HEADER_FONT = Font(bold=True, color=WHITE)
_BANNER_FILL = _solid(BANNER_COLOR)
_BANNER_FONT = Font(bold=True, color=WHITE, size=14)
_TITLE_FONT = Font(bold=True, size=12, color=HEADER_COLOR)
_LABEL_FONT = Font(bold=True)
_WRAP = Alignment(wrap_text=True, vertical="top")


# --- Cell values -------------------------------------------------------------------------------


def _text(value: str) -> str:
    """Text safe to store: no XML-illegal control characters, within Excel's cell limit, and
    formula-like text `'`-prefixed so it is shown, never run."""
    clean = ILLEGAL_CHARACTERS_RE.sub("", value)[:_MAX_CELL_CHARS]
    return neutralize_formula_value(clean)


def _grid_value(cell: object, *, from_csv: bool) -> object:
    """A source cell as the export stores it."""
    if cell is None:
        return None
    if isinstance(cell, str):
        if from_csv and _PLAIN_NUMBER.fullmatch(stripped := cell.strip()):
            return float(stripped) if "." in stripped else int(stripped)
        return _text(str(cell))
    if isinstance(cell, bool | int):
        return cell
    if isinstance(cell, float):
        return cell if math.isfinite(cell) else str(cell)
    if isinstance(cell, datetime):
        # Excel has no time zones; an aware value is stored as naive UTC.
        return cell.astimezone(UTC).replace(tzinfo=None) if cell.tzinfo is not None else cell
    if isinstance(cell, date | time):
        return cell
    return _text(str(cell))


def _cell(
    sheet: WriteOnlyWorksheet,
    value: object,
    *,
    fill: PatternFill | None = None,
    border: Border | None = None,
    font: Font | None = None,
    alignment: Alignment | None = None,
    comment: str | None = None,
) -> WriteOnlyCell:
    if isinstance(value, str):
        value = _text(value)
    cell = WriteOnlyCell(sheet, value=value)
    if isinstance(value, str):
        cell.data_type = "s"  # explicit: never a formula
    if fill is not None:
        cell.fill = fill
    if border is not None:
        cell.border = border
    if font is not None:
        cell.font = font
    if alignment is not None:
        cell.alignment = alignment
    if comment is not None:
        note = Comment(ILLEGAL_CHARACTERS_RE.sub("", comment), COMMENT_AUTHOR)
        note.width, note.height = 320, 160
        cell.comment = note
    return cell


def _by_severity(findings: Iterable[ReportFinding]) -> list[ReportFinding]:
    return sorted(findings, key=lambda finding: SEVERITIES.index(finding.severity))  # stable


def _highest(findings: Iterable[ReportFinding]) -> AnomalySeverity | None:
    return min((finding.severity for finding in findings), key=SEVERITIES.index, default=None)


def _describe(findings: Iterable[ReportFinding]) -> str:
    return "\n\n".join(
        f"[{finding.severity}] {finding.anomaly_type}\n"
        f"Observed: {finding.observed_value}\n"
        f"Expected: {finding.expected_or_threshold}"
        for finding in _by_severity(findings)
    )


def _set_widths(sheet: WriteOnlyWorksheet, widths: Sequence[float]) -> None:
    for position, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(position)].width = width


# --- Sheet 1: Executive KPI Dashboard ----------------------------------------------------------


def _write_dashboard(sheet: WriteOnlyWorksheet, context: ExportContext) -> None:
    summary = context.summary
    report = context.executive_report
    _set_widths(sheet, (30, 44, 16, 40, 16, 16, 60))

    def title(text: str) -> None:
        sheet.append([_cell(sheet, text, font=_TITLE_FONT)])

    def header(*labels: str) -> None:
        sheet.append(
            [_cell(sheet, label, fill=_HEADER_FILL, font=_HEADER_FONT) for label in labels]
        )

    def labelled(label: str, *values: object) -> None:
        sheet.append([_cell(sheet, label, font=_LABEL_FONT), *(_cell(sheet, v) for v in values)])

    banner = "Quantis Cloud - Highlighted Audit Workpaper"
    sheet.append(
        [_cell(sheet, banner, fill=_BANNER_FILL, font=_BANNER_FONT)]
        + [_cell(sheet, None, fill=_BANNER_FILL) for _ in range(6)]
    )
    sheet.append([])
    completed = (
        context.completed_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        if context.completed_at is not None
        else ""
    )
    labelled("Filename", context.filename)
    labelled("Job ID", str(context.job_id))
    labelled("Source Format", context.file_format)
    labelled("Sheet Audited", summary.sheet_name or "Not applicable (CSV)")
    labelled("Total Rows", context.row_count)
    labelled("Total Columns", context.column_count)
    labelled("Total Detected Anomalies", summary.total_detected_anomalies)
    labelled("Persisted Findings", summary.persisted_anomaly_count)
    labelled("Completed At UTC", completed)
    sheet.append([])

    title("Severity Breakdown")
    header("Severity", "Count")
    for severity in SEVERITIES:
        sheet.append(
            [
                _cell(sheet, severity, fill=_FILLS[severity], border=_BORDERS[severity]),
                _cell(sheet, summary.anomaly_counts_by_severity.get(severity, 0)),
            ]
        )
    sheet.append([])

    title("Anomalies by Class")
    header("Anomaly Class", "Count")
    for anomaly_type in ANOMALY_TYPES:
        sheet.append(
            [
                _cell(sheet, anomaly_type),
                _cell(sheet, summary.anomaly_counts_by_type.get(anomaly_type, 0)),
            ]
        )
    sheet.append([])

    title("Benford's Law Analysis")
    header("Column", "Eligible", "Sample Size", "Chi-Square", "p-value", "Critical Value", "Status")
    for analysis in summary.benford_analyses:
        sheet.append(
            [
                _cell(sheet, analysis.column_name),
                _cell(sheet, "Yes" if analysis.eligible else "No"),
                _cell(sheet, analysis.sample_size),
                _cell(sheet, analysis.chi_square),
                _cell(sheet, analysis.p_value),
                _cell(sheet, analysis.critical_value),
                _cell(sheet, analysis.status),
            ]
        )
    if not summary.benford_analyses:
        sheet.append([_cell(sheet, "No numeric column was analyzed.")])
    sheet.append([])

    title("Executive Summary")
    sheet.append([_cell(sheet, report.executive_summary, alignment=_WRAP)])
    labelled(
        "Financial Exposure", report.total_calculated_financial_exposure, report.exposure_currency
    )
    labelled("Exposure Column", report.exposure_column or "No monetary column identified")
    labelled("Report Source", report.model_name)
    labelled(
        "Report Generated At UTC",
        report.generated_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
    )
    sheet.append([])

    title("Priority Remediation Actions")
    header("Priority", "Control Area", "Action")
    for action in report.priority_remediation_actions:
        sheet.append(
            [
                _cell(sheet, action.priority),
                _cell(sheet, action.control_area),
                _cell(sheet, action.action, alignment=_WRAP),
            ]
        )
    sheet.append([])

    title("Key Risk Patterns")
    header("Anomaly Class", "Headline", "Severity", "Narrative", "Findings", "Columns", "Impact")
    for pattern in report.key_patterns:
        severity = pattern.severity
        sheet.append(
            [
                _cell(sheet, pattern.anomaly_type),
                _cell(sheet, pattern.headline, alignment=_WRAP),
                _cell(sheet, severity, fill=_FILLS[severity], border=_BORDERS[severity]),
                _cell(sheet, pattern.narrative, alignment=_WRAP),
                _cell(sheet, pattern.anomaly_count),
                _cell(sheet, ", ".join(pattern.affected_columns)),
                _cell(sheet, pattern.financial_risk_impact, alignment=_WRAP),
            ]
        )


# --- Sheet 2: Highlighted Audited Data ---------------------------------------------------------


def _load_source(source: bytes | None, context: ExportContext) -> Any:
    """The source table as the audit engine read it, or None when it cannot be rebuilt."""
    if source is None:
        return None
    loader = _load_csv if context.file_format == "CSV" else _load_xlsx
    try:
        return loader(
            source,
            max_rows=context.max_rows,
            max_columns=context.max_columns,
            max_physical_rows=MAX_PHYSICAL_ROWS_STANDARD,
            is_demo=False,
        )
    except SpreadsheetAuditError:
        logger.warning("The source spreadsheet could not be re-read for the export")
        return None


@dataclass(slots=True)
class _Placement:
    """Where each finding lands on the data sheet (0-based column positions)."""

    cells: dict[tuple[int, int], list[ReportFinding]]
    rows: dict[int, list[ReportFinding]]
    headers: dict[int, list[ReportFinding]]


def _place(findings: Iterable[ReportFinding], headers: Sequence[str]) -> _Placement:
    positions = {name: position for position, name in enumerate(headers)}
    placement = _Placement(defaultdict(list), defaultdict(list), defaultdict(list))
    for finding in findings:
        column = positions.get(finding.column_name) if finding.column_name is not None else None
        if finding.row_index is None:
            if column is not None:
                placement.headers[column].append(finding)
        elif column is None:  # duplicates: the whole row
            placement.rows[finding.row_index].append(finding)
        else:
            placement.cells[(finding.row_index, column)].append(finding)
    return placement


def _write_data(sheet: WriteOnlyWorksheet, source: bytes | None, context: ExportContext) -> None:
    table = _load_source(source, context)
    headers = list(context.summary.sanitized_headers)
    if table is not None and len(headers) != len(table.raw_headers):
        headers = sanitize_headers(table.raw_headers)
    placement = _place(context.findings, headers)
    _set_widths(sheet, [min(max(len(name) + 4, 12), 48) for name in headers])
    sheet.freeze_panes = "A2"

    header_cells = []
    for position, name in enumerate(headers):
        flagged = placement.headers.get(position, [])
        severity = _highest(flagged)
        header_cells.append(
            _cell(
                sheet,
                name,
                fill=_HEADER_FILL,
                font=_HEADER_FONT,
                border=_HEADER_BORDERS[severity] if severity is not None else None,
                comment=_describe(flagged) if flagged else None,
            )
        )
    sheet.append(header_cells)

    if table is None:
        sheet.append([_cell(sheet, SOURCE_UNAVAILABLE_NOTICE, alignment=_WRAP)])
        return

    from_csv = context.file_format == "CSV"
    flagged_rows = set(placement.rows) | {row for row, _ in placement.cells}
    # Rows are released as they are written, so the parsed table shrinks while the sheet grows.
    rows = table.rows
    rows.reverse()
    physical = context.row_index_basis == "PHYSICAL"
    for row_index in table.row_numbers if physical else range(1, len(rows) + 1):
        row = rows.pop()
        values = [_grid_value(cell, from_csv=from_csv) for cell in row]
        if row_index not in flagged_rows and not any(
            isinstance(value, str) and value in _ERROR_LITERALS for value in values
        ):
            sheet.append(values)  # clean rows stream without cell objects
            continue
        row_findings = placement.rows.get(row_index, [])
        cells = []
        for position, value in enumerate(values):
            own = placement.cells.get((row_index, position), [])
            noted = own + row_findings if position == 0 else own
            severity = _highest(own + row_findings)
            cells.append(
                _cell(
                    sheet,
                    value,
                    fill=_FILLS[severity] if severity is not None else None,
                    border=_BORDERS[severity] if severity is not None else None,
                    comment=_describe(noted) if noted else None,
                )
            )
        sheet.append(cells)


# --- Sheet 3: Anomaly Findings Log -------------------------------------------------------------


def _write_findings(sheet: WriteOnlyWorksheet, context: ExportContext) -> None:
    _set_widths(sheet, (8, 12, 28, 12, 24, 48, 48))
    sheet.freeze_panes = "A2"
    sheet.append(
        [_cell(sheet, label, fill=_HEADER_FILL, font=_HEADER_FONT) for label in FINDINGS_HEADERS]
    )
    for rank, finding in enumerate(context.findings, start=1):
        severity = finding.severity
        sheet.append(
            [
                _cell(sheet, rank),
                _cell(sheet, severity, fill=_FILLS[severity], border=_BORDERS[severity]),
                _cell(sheet, finding.anomaly_type),
                _cell(sheet, finding.row_index),
                _cell(sheet, finding.column_name),
                _cell(sheet, finding.observed_value),
                _cell(sheet, finding.expected_or_threshold),
            ]
        )
    last_column = get_column_letter(len(FINDINGS_HEADERS))
    sheet.auto_filter.ref = f"A1:{last_column}{len(context.findings) + 1}"


# --- Workbook and file name --------------------------------------------------------------------


def build_highlighted_audit_workbook(source: bytes | None, context: ExportContext) -> bytes:
    """The 3-sheet `.xlsx` workbook. Blocking and CPU-bound: run it in a worker thread."""
    workbook = Workbook(write_only=True)
    _write_dashboard(workbook.create_sheet(DASHBOARD_SHEET), context)
    _write_data(workbook.create_sheet(DATA_SHEET), source, context)
    _write_findings(workbook.create_sheet(FINDINGS_SHEET), context)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def sanitize_export_filename(filename: str) -> str:
    """`<stem>_audit_report.xlsx` with an ASCII stem safe in a `Content-Disposition` header."""
    base = re.split(r"[\\/]", filename)[-1]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    ascii_stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_stem).strip("._-")
    safe = safe[:MAX_EXPORT_STEM_LENGTH].rstrip("._-")
    return f"{safe or DEFAULT_EXPORT_STEM}{EXPORT_FILENAME_SUFFIX}"


# --- Endpoint service --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExportedWorkbook:
    """The workbook's bytes, streamed by the API (`ENV=local`: 200)."""

    content: bytes
    filename: str


@dataclass(frozen=True, slots=True)
class SignedWorkbookUrl:
    """A time-limited URL to the stored workbook (`ENV=production`: served as JSON).

    `filename` is the attachment name the URL was signed with.
    """

    url: str
    expires_at: datetime
    filename: str


ExportResult = ExportedWorkbook | SignedWorkbookUrl


async def _signed(storage: StorageProvider, key: str, filename: str) -> SignedWorkbookUrl | None:
    """A signed URL for the stored workbook, or None when storage serves no URLs.

    Raises `FileNotFoundError` when the object is gone.
    """
    signed = await storage.signed_download_url(
        key,
        download_filename=filename,
        expires_seconds=get_settings().GCS_SIGNED_URL_EXPIRE_SECONDS,
    )
    return None if signed is None else SignedWorkbookUrl(*signed, filename=filename)


async def _stored_export(storage: StorageProvider, key: str, filename: str) -> ExportResult | None:
    """The cached workbook: signed when storage signs (its bytes are not read then), else read.

    None when the object is gone (an evicted tmpfs file or a bucket lifecycle deletion). Raises
    503 `STORAGE_UNAVAILABLE` when it can be neither signed nor read.
    """
    try:
        signed = await _signed(storage, key, filename)
    except FileNotFoundError:
        return None
    except OSError:
        logger.warning("Could not sign %s; delivering its bytes", key, exc_info=True)
        signed = None
    if signed is not None:
        return signed
    try:
        return ExportedWorkbook(await storage.read(key), filename)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise storage_unavailable(exc) from exc


async def _source_bytes(
    job_id: uuid.UUID, file_format: AuditFileFormat, is_sample: bool, storage: StorageProvider
) -> bytes | None:
    """The audited upload, or None when it is gone; a seeded sample is rebuilt in memory.

    Raises 503 `STORAGE_UNAVAILABLE` when it cannot be read: taken for a missing one, it would
    leave a workbook without its data sheet in the cache.
    """
    sample = next((s for s in demo_seed.SAMPLE_AUDITS if s.job_id == job_id), None)
    if is_sample and sample is not None:
        return await asyncio.to_thread(sample.build)
    try:
        return await storage.read(upload_key(job_id, file_format))
    except FileNotFoundError:
        logger.warning("The source spreadsheet of job %s is no longer stored", job_id)
        return None
    except OSError as exc:
        raise storage_unavailable(exc) from exc


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def export_audit_workbook_for_user(
    session: AsyncSession, user: User, job_id: uuid.UUID, storage: StorageProvider
) -> ExportResult:
    """The cached workbook, or a new one built and cached under `export_key(job_id)`.

    When the storage signs download URLs (GCS), the result is a signed URL to the stored workbook
    instead of its bytes; a cached workbook is then read back only when it cannot be signed.

    The session's connection is released before the build waits for the audit worker slot, and
    the source is read inside the slot, so at most `AUDIT_WORKER_CONCURRENCY` spreadsheets are
    held in memory by audits and exports together.
    """
    job = await audit_service.get_audit_job_for_user(
        session, user, job_id, with_summary=True, with_report="en"
    )
    if job.status != "COMPLETED":
        raise AppError(
            ErrorCode.AUDIT_JOB_NOT_COMPLETED,
            JOB_NOT_COMPLETED_DETAIL,
            status_code=status.HTTP_409_CONFLICT,
        )
    filename = sanitize_export_filename(job.filename)
    if job.export_storage_key is not None:
        stored = await _stored_export(storage, job.export_storage_key, filename)
        if stored is not None:
            return stored
        logger.info("Cached export of job %s is gone; rebuilding it", job_id)

    summary = metadata_summary_of(job.metadata_summary, job.anomaly_count)
    anomalies = await session.scalars(
        select(Anomaly).where(Anomaly.audit_job_id == job_id).order_by(*audit_service.REPORT_ORDER)
    )
    findings = [ReportFinding.from_anomaly(anomaly) for anomaly in anomalies]
    row_count, column_count = job.row_count or 0, job.column_count or 0
    report = cached_report(job.executive_report)
    if report is None:
        report_context = ReportContext(
            job_id=job_id,
            filename=job.filename,
            row_count=row_count,
            column_count=column_count,
            summary=summary,
            findings=findings,
        )
        report = build_deterministic_fallback_report(
            report_context,
            compute_financial_exposure(summary, findings),
            generated_at=_utcnow(),
        )
    settings = get_settings()
    context = ExportContext(
        job_id=job_id,
        filename=job.filename,
        # The CHECK constraints on audit_jobs guarantee one of the literals, here and below.
        file_format=cast(AuditFileFormat, job.file_format),
        row_count=row_count,
        column_count=column_count,
        completed_at=job.completed_at,
        summary=summary,
        findings=findings,
        row_index_basis=cast(AuditRowIndexBasis, job.row_index_basis),
        executive_report=report,
        max_rows=settings.MAX_ROWS_STANDARD,
        max_columns=settings.MAX_COLUMNS_STANDARD,
    )
    is_sample = job.is_sample
    # The report the workbook quotes; a newer one makes the build stale (see the UPDATE below).
    report_generated_at = job.executive_report_generated_at
    await session.commit()  # nothing pending; this returns the connection to the pool

    async with audit_service.worker_slot():
        # Another request (a second tab, another demo session) may have cached it meanwhile.
        cached_key = await session.scalar(
            select(AuditJob.export_storage_key).where(AuditJob.id == job_id)
        )
        await session.commit()
        if cached_key is not None:
            stored = await _stored_export(storage, cached_key, filename)
            if stored is not None:
                return stored
        source = await _source_bytes(job_id, context.file_format, is_sample, storage)
        content = await asyncio.to_thread(build_highlighted_audit_workbook, source, context)
        del source

    key = export_key(job_id)
    try:
        await storage.save(key, content)
    except OSError:
        # e.g. a full upload tmpfs: the workbook is built, so deliver it uncached.
        logger.warning("Could not cache the export of job %s", job_id, exc_info=True)
        return ExportedWorkbook(content, filename)
    # Cached only if no new executive report was written during the build.
    result = await session.execute(
        update(AuditJob)
        .where(
            AuditJob.id == job_id,
            AuditJob.executive_report_generated_at.is_not_distinct_from(report_generated_at),
        )
        .values(export_storage_key=key)
    )
    await session.commit()
    if cast(CursorResult[Any], result).rowcount == 0:
        logger.info("The report of job %s changed during the export; not caching it", job_id)
    try:
        # The object just saved holds exactly this build, recorded on the job or not.
        signed = await _signed(storage, key, filename)
    except OSError:
        # Gone already, or signing refused: the bytes are in hand, so deliver them.
        logger.warning("Could not sign the export of job %s", job_id, exc_info=True)
        signed = None
    return signed or ExportedWorkbook(content, filename)
