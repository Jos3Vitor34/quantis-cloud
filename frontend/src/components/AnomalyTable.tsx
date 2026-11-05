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

const SELECT_CLASS =
  "mt-1 block w-full rounded-md border border-ink/40 bg-white px-3 py-2 text-base focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-pen sm:w-60";
const PAGE_BUTTON_CLASS =
  "rounded-md border border-ink/40 bg-white px-3 py-1.5 text-sm font-medium hover:border-pen hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:border-ink/40 aria-disabled:hover:text-ink";

function Muted({ children }: { children: ReactNode }) {
  return <span className="text-ink/70 italic">{children}</span>;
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
          <label htmlFor={typeId} className="text-sm font-medium">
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
          <label htmlFor={severityId} className="text-sm font-medium">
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
        <p className="mt-6 font-medium">
          {filtered ? "No findings match these filters." : "No findings. Every check passed."}
        </p>
      ) : (
        <>
          <div
            // Wide tables scroll inside their own box, never the page; focusable for keyboards.
            tabIndex={0}
            role="region"
            aria-label="Findings table"
            className="mt-6 overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
          >
            <table
              className={`w-full min-w-[44rem] text-left text-sm ${busy ? "opacity-60" : ""}`}
            >
              <caption className="sr-only">Findings</caption>
              <thead>
                <tr className="border-b-2 border-ink/70">
                  <th scope="col" className="py-2 pr-3 font-semibold">
                    Severity
                  </th>
                  <th scope="col" className="py-2 pr-3 font-semibold">
                    Finding
                  </th>
                  <th scope="col" className="py-2 pr-3 text-right font-semibold">
                    Row
                  </th>
                  <th scope="col" className="py-2 pr-3 font-semibold">
                    Column
                  </th>
                  <th scope="col" className="py-2 pr-3 font-semibold">
                    Value
                  </th>
                  <th scope="col" className="py-2 font-semibold">
                    Expected
                  </th>
                </tr>
              </thead>
              <tbody>
                {anomalies.map((finding) => (
                  <tr key={finding.id} className="border-b border-rule align-top">
                    <td className="py-2 pr-3">
                      <SeverityBadge severity={finding.severity} />
                    </td>
                    <td className="py-2 pr-3 font-medium">
                      {ANOMALY_TYPE_LABELS[finding.anomaly_type]}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {finding.row_index === null ? (
                        <Muted>Whole column</Muted>
                      ) : (
                        formatCount(finding.row_index)
                      )}
                    </td>
                    <td className="py-2 pr-3 break-words">
                      {finding.column_name === null ? (
                        <Muted>Whole row</Muted>
                      ) : (
                        <Breakable text={finding.column_name} />
                      )}
                    </td>
                    <td className="max-w-[16rem] py-2 pr-3 break-all tabular-nums">
                      {finding.observed_value === "" ? (
                        <Muted>Blank</Muted>
                      ) : (
                        finding.observed_value
                      )}
                    </td>
                    <td className="max-w-[14rem] py-2 break-all tabular-nums">
                      {finding.expected_or_threshold}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {neutralized && (
            <p className="mt-2 max-w-[60ch] text-sm">
              Values that would run as spreadsheet formulas are shown with a leading apostrophe
              (&apos;) that disables them.
            </p>
          )}
        </>
      )}

      {total > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p aria-live="polite" className="text-sm tabular-nums">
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
