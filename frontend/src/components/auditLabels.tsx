import { Fragment } from "react";

import {
  JudgementChip,
  lifecycleOf,
  ProvenanceTag,
  severityRank,
  StatusMark,
} from "./ui/Badges";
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

/** The severity in words on a tint that ranks it, with a rank glyph; never colour alone. */
export function SeverityBadge({ severity }: { severity: AnomalySeverity }) {
  return <JudgementChip rank={severityRank(severity)}>{SEVERITY_LABELS[severity]}</JudgementChip>;
}

/** A read-only sample (audit or batch) included with demo sessions. */
export function SampleBadge({
  title = "A read-only sample included with demo sessions",
}: {
  title?: string;
}) {
  return (
    <ProvenanceTag tone="highlight" title={title}>
      Sample
    </ProvenanceTag>
  );
}

/** Where an audit job is: a glyph and a word. */
export function AuditStatusMark({ status }: { status: AuditJobStatus }) {
  return <StatusMark state={lifecycleOf(status)}>{STATUS_LABELS[status]}</StatusMark>;
}

const integer = new Intl.NumberFormat("en-US");

export function formatCount(value: number): string {
  return integer.format(value);
}

export function formatPercent(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}

/** Figures print a true minus sign (U+2212), which lines up with the plus and the digits. */
export function withTrueMinus(formatted: string): string {
  return formatted.replace(/^-/, "−");
}
