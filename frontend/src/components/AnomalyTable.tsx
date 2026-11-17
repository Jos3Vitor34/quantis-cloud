import { useId } from "react";
import type { ReactNode } from "react";

import {
  ANOMALY_TYPE_LABELS,
  ANOMALY_TYPES,
  Breakable,
  formatCount,
  SEVERITIES,
  SEVERITY_LABELS,
  SeverityBadge,
} from "./auditLabels";
import { buttonClass, FIELD, FIELD_LABEL } from "./ui/controls";
import { cx } from "./ui/cx";
import { Cell, DataTable, HeaderCell, Row, TableRegion } from "./ui/DataTable";
import { Identifier } from "./ui/Surface";
import type { AnomalyResponse, AnomalySeverity, AnomalyType } from "../types/audit";

export interface AnomalyFilters {
  anomalyType: AnomalyType | null;
  severity: AnomalySeverity | null;
}

export interface AnomalyTableProps extends AnomalyFilters {
  /** The current page of findings, already filtered and ordered by the server. */
  anomalies: AnomalyResponse[];
  /** Findings that match the filters, across every page. */
  total: number;
  limit: number;
  offset: number;
  onFilterChange: (next: AnomalyFilters) => void;
  onPageChange: (offset: number) => void;
  /** A new page or filter is loading; the current rows stay until it arrives. */
  busy?: boolean;
}

// FIELD sets `w-full`; the breakpoint width only applies from `sm`, so the two never compete.
const SELECT_CLASS = cx(FIELD, "sm:w-60");
const PAGE_BUTTON_CLASS = buttonClass({
  variant: "secondary",
  size: "sm",
  disabledCursor: "not-allowed",
});

/** Placeholders for cells a finding does not have: tertiary ink, never italic. */
function Muted({ children }: { children: ReactNode }) {
  return <span className="text-ink-3">{children}</span>;
}

/** A value the engine neutralized with a leading apostrophe is a payload: set it as one. */
function ObservedValue({ value }: { value: string }) {
  if (value === "") {
    return <Muted>Blank</Muted>;
  }
  return value.startsWith("'") ? <Identifier>{value}</Identifier> : <>{value}</>;
}

/** Findings of one audit: filter by type and severity, page through the persisted rows. */
export function AnomalyTable({
  anomalies,
  total,
  limit,
  offset,
  anomalyType,
  severity,
  onFilterChange,
  onPageChange,
  busy = false,
}: AnomalyTableProps) {
  const typeId = useId();
  const severityId = useId();
  const filtered = anomalyType !== null || severity !== null;
  const first = offset + 1;
  const last = offset + anomalies.length;
  const neutralized = anomalies.some((finding) => finding.observed_value.startsWith("'"));
  const atStart = offset === 0;
  const atEnd = offset + limit >= total;

  return (
    <div aria-busy={busy}>
      <div className="flex flex-col gap-4 sm:flex-row">
        <div>
          <label htmlFor={typeId} className={FIELD_LABEL}>
            Finding type
          </label>
          <select
            id={typeId}
            value={anomalyType ?? ""}
            onChange={(event) => {
              onFilterChange({
                anomalyType: event.target.value === "" ? null : (event.target.value as AnomalyType),
                severity,
              });
            }}
            className={SELECT_CLASS}
          >
            <option value="">All types</option>
            {ANOMALY_TYPES.map((type) => (
              <option key={type} value={type}>
                {ANOMALY_TYPE_LABELS[type]}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={severityId} className={FIELD_LABEL}>
            Severity
          </label>
          <select
            id={severityId}
            value={severity ?? ""}
            onChange={(event) => {
              onFilterChange({
                anomalyType,
                severity:
                  event.target.value === "" ? null : (event.target.value as AnomalySeverity),
              });
            }}
            className={SELECT_CLASS}
          >
            <option value="">All severities</option>
            {SEVERITIES.map((level) => (
              <option key={level} value={level}>
                {SEVERITY_LABELS[level]}
              </option>
            ))}
          </select>
        </div>
      </div>

      {total === 0 ? (
        <p className="mt-6 text-prose font-medium">
          {filtered ? "No findings match these filters." : "No findings. Every check passed."}
        </p>
      ) : (
        <>
          <TableRegion label="Findings table" className="mt-6">
            <DataTable caption="Findings" className={cx("min-w-[44rem]", busy && "opacity-60")}>
              <thead>
                <tr>
                  <HeaderCell>Severity</HeaderCell>
                  <HeaderCell>Finding</HeaderCell>
                  <HeaderCell numeric>Row</HeaderCell>
                  <HeaderCell>Column</HeaderCell>
                  <HeaderCell>Value</HeaderCell>
                  <HeaderCell>Expected</HeaderCell>
                </tr>
              </thead>
              <tbody>
                {anomalies.map((finding) => (
                  <Row key={finding.id}>
                    <Cell>
                      <SeverityBadge severity={finding.severity} />
                    </Cell>
                    <Cell className="font-medium">{ANOMALY_TYPE_LABELS[finding.anomaly_type]}</Cell>
                    <Cell numeric>
                      {finding.row_index === null ? (
                        <Muted>Whole column</Muted>
                      ) : (
                        formatCount(finding.row_index)
                      )}
                    </Cell>
                    <Cell className="break-words">
                      {finding.column_name === null ? (
                        <Muted>Whole row</Muted>
                      ) : (
                        <Breakable text={finding.column_name} />
                      )}
                    </Cell>
                    <Cell className="max-w-[16rem] break-all tabular-nums">
                      <ObservedValue value={finding.observed_value} />
                    </Cell>
                    <Cell className="max-w-[14rem] break-all text-ink-2 tabular-nums">
                      {finding.expected_or_threshold}
                    </Cell>
                  </Row>
                ))}
              </tbody>
            </DataTable>
          </TableRegion>
          {neutralized && (
            <p className="mt-2 max-w-[60ch] text-ui text-ink-2">
              Values that would run as spreadsheet formulas are shown with a leading apostrophe
              (&apos;) that disables them.
            </p>
          )}
        </>
      )}

      {total > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p aria-live="polite" className="text-ui text-ink-3 tabular-nums">
            Showing {formatCount(first)}–{formatCount(last)} of {formatCount(total)}{" "}
            {total === 1 ? "finding" : "findings"}
          </p>
          <div className="flex gap-2">
            {/* aria-disabled, not `disabled`: reaching the last page keeps focus on the button. */}
            <button
              type="button"
              aria-disabled={atStart}
              onClick={() => {
                if (!atStart) {
                  onPageChange(Math.max(0, offset - limit));
                }
              }}
              className={PAGE_BUTTON_CLASS}
            >
              Previous page
            </button>
            <button
              type="button"
              aria-disabled={atEnd}
              onClick={() => {
                if (!atEnd) {
                  onPageChange(offset + limit);
                }
              }}
              className={PAGE_BUTTON_CLASS}
            >
              Next page
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
