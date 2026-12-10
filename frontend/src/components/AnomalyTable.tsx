import { useId } from "react";
import type { ReactNode } from "react";

import { ANOMALY_TYPES, Breakable, SEVERITIES, SeverityBadge } from "./auditLabels";
import { Button } from "./ui/Button";
import { FIELD, FIELD_LABEL } from "./ui/controls";
import { cx } from "./ui/cx";
import { Cell, DataTable, HeaderCell, Row, TableRegion } from "./ui/DataTable";
import { Identifier } from "./ui/Surface";
import { useI18n } from "../i18n/I18nProvider";
import {
  ENGINE_BLANK,
  localizeExpectedThreshold,
  localizeObservedValue,
} from "../i18n/localizeRules";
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

/** Placeholders for cells a finding does not have: tertiary ink, never italic. */
function Muted({ children }: { children: ReactNode }) {
  return <span className="text-ink-3">{children}</span>;
}

/** A value the engine neutralized with a leading apostrophe is a payload: set it as one. */
function ObservedValue({ value }: { value: string }) {
  const { t, locale } = useI18n();
  if (value === "" || value === ENGINE_BLANK) {
    return <Muted>{t.anomalyTable.blank}</Muted>;
  }
  return value.startsWith("'") ? (
    <Identifier>{value}</Identifier>
  ) : (
    <>{localizeObservedValue(value, locale)}</>
  );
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
  const { t, format, locale } = useI18n();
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
            {t.anomalyTable.typeFilter}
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
            <option value="">{t.anomalyTable.allTypes}</option>
            {ANOMALY_TYPES.map((type) => (
              <option key={type} value={type}>
                {t.labels.anomalyType[type]}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={severityId} className={FIELD_LABEL}>
            {t.anomalyTable.severityFilter}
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
            <option value="">{t.anomalyTable.allSeverities}</option>
            {SEVERITIES.map((level) => (
              <option key={level} value={level}>
                {t.labels.severity[level]}
              </option>
            ))}
          </select>
        </div>
      </div>

      {total === 0 ? (
        <p className="mt-6 text-prose font-medium">
          {filtered ? t.anomalyTable.noMatch : t.anomalyTable.none}
        </p>
      ) : (
        <>
          <TableRegion label={t.anomalyTable.tableLabel} className="mt-6">
            <DataTable
              caption={t.anomalyTable.caption}
              className={cx("min-w-[44rem]", busy && "opacity-60")}
            >
              <thead>
                <tr>
                  <HeaderCell>{t.anomalyTable.colSeverity}</HeaderCell>
                  <HeaderCell>{t.anomalyTable.colFinding}</HeaderCell>
                  <HeaderCell numeric>{t.anomalyTable.colRow}</HeaderCell>
                  <HeaderCell>{t.anomalyTable.colColumn}</HeaderCell>
                  <HeaderCell>{t.anomalyTable.colValue}</HeaderCell>
                  <HeaderCell>{t.anomalyTable.colExpected}</HeaderCell>
                </tr>
              </thead>
              <tbody>
                {anomalies.map((finding) => (
                  <Row key={finding.id}>
                    <Cell className="whitespace-nowrap">
                      <SeverityBadge severity={finding.severity} />
                    </Cell>
                    <Cell className="font-medium whitespace-nowrap">
                      {t.labels.anomalyType[finding.anomaly_type]}
                    </Cell>
                    <Cell numeric className="whitespace-nowrap">
                      {finding.row_index === null ? (
                        <Muted>{t.anomalyTable.wholeColumn}</Muted>
                      ) : (
                        format.count(finding.row_index)
                      )}
                    </Cell>
                    <Cell className="break-words">
                      {finding.column_name === null ? (
                        <Muted>{t.anomalyTable.wholeRow}</Muted>
                      ) : (
                        <Breakable text={finding.column_name} />
                      )}
                    </Cell>
                    <Cell className="max-w-[22rem] break-words tabular-nums">
                      <ObservedValue value={finding.observed_value} />
                    </Cell>
                    <Cell className="max-w-[20rem] break-words text-ink-2 tabular-nums">
                      {localizeExpectedThreshold(finding.expected_or_threshold, locale)}
                    </Cell>
                  </Row>
                ))}
              </tbody>
            </DataTable>
          </TableRegion>
          {neutralized && (
            <p className="mt-2 max-w-[60ch] text-ui text-ink-2">{t.anomalyTable.neutralized}</p>
          )}
        </>
      )}

      {total > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p aria-live="polite" className="text-ui text-ink-3 tabular-nums">
            {t.anomalyTable.showing(
              format.count(first),
              format.count(last),
              format.count(total),
              total,
            )}
          </p>
          <div className="flex gap-2">
            {/* aria-disabled, not `disabled`: reaching the last page keeps focus on the button. */}
            <Button
              variant="secondary"
              size="sm"
              disabledCursor="not-allowed"
              aria-disabled={atStart}
              onClick={() => {
                if (!atStart) {
                  onPageChange(Math.max(0, offset - limit));
                }
              }}
            >
              {t.anomalyTable.previous}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabledCursor="not-allowed"
              aria-disabled={atEnd}
              onClick={() => {
                if (!atEnd) {
                  onPageChange(offset + limit);
                }
              }}
            >
              {t.anomalyTable.next}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
