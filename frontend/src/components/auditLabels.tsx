import { Fragment } from "react";

import type { AnomalySeverity, AnomalyType, AuditJobStatus } from "../types/audit";

/**
 * File and column names with line-break opportunities after `_`, `-` and `.`, so
 * `FY2026_Travel_Expense` wraps between words rather than mid-word.
 */
export function Breakable({ text }: { text: string }) {
  const parts = text.split(/(?<=[_.-])/);
  return (
    <>
      {parts.map((part, index) => (
        // The parts of one string never reorder, so their position is a stable key.
        <Fragment key={index}>
          {index > 0 && <wbr />}
          {part}
        </Fragment>
      ))}
    </>
  );
}

/** Display order and names; the API's own order of severities is most severe first. */
export const ANOMALY_TYPE_LABELS: Record<AnomalyType, string> = {
  BENFORD_VIOLATION: "Benford deviation",
  OUTLIER_IQR: "Outlier (IQR)",
  OUTLIER_MODIFIED_ZSCORE: "Outlier (modified z-score)",
  DUPLICATE_EXACT: "Exact duplicate",
  DUPLICATE_PARTIAL: "Partial duplicate",
  FORMULA_INJECTION: "Formula injection",
  MISSING_VALUE: "Missing value",
};

export const SEVERITY_LABELS: Record<AnomalySeverity, string> = {
  CRITICAL: "Critical",
  HIGH: "High",
  MEDIUM: "Medium",
  LOW: "Low",
};

export const SEVERITIES = Object.keys(SEVERITY_LABELS) as AnomalySeverity[];
export const ANOMALY_TYPES = Object.keys(ANOMALY_TYPE_LABELS) as AnomalyType[];

export const STATUS_LABELS: Record<AuditJobStatus, string> = {
  PENDING: "Pending",
  PROCESSING: "Running",
  COMPLETED: "Complete",
  FAILED: "Failed",
};

const SEVERITY_STYLES: Record<AnomalySeverity, string> = {
  CRITICAL: "bg-error text-white",
  HIGH: "bg-alarm text-error",
  MEDIUM: "bg-flag text-ink",
  LOW: "bg-white text-ink ring-1 ring-inset ring-rule",
};

/** The severity in words on a tint that ranks it; never colour alone. */
export function SeverityBadge({ severity }: { severity: AnomalySeverity }) {
  return (
    <span
      className={`inline-block rounded-sm px-1.5 py-0.5 text-xs font-semibold whitespace-nowrap ${SEVERITY_STYLES[severity]}`}
    >
      {SEVERITY_LABELS[severity]}
    </span>
  );
}

export function SampleBadge() {
  return (
    <span
      title="A read-only sample audit included with demo sessions"
      className="inline-block rounded-sm bg-flag px-1.5 py-0.5 text-xs font-medium"
    >
      Sample
    </span>
  );
}

const integer = new Intl.NumberFormat("en-US");

export function formatCount(value: number): string {
  return integer.format(value);
}

export function formatPercent(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}
