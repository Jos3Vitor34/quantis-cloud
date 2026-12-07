import { Fragment } from "react";

import {
  JudgementChip,
  lifecycleOf,
  ProvenanceTag,
  severityRank,
  StatusMark,
} from "./ui/Badges";
import { en } from "../i18n/en";
import { useI18n } from "../i18n/I18nProvider";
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

/**
 * Display order, taken from the English labels; the API's own order of severities is most
 * severe first. Components word them with `t.labels` from `useI18n()`.
 */
export const SEVERITIES = Object.keys(en.labels.severity) as AnomalySeverity[];
export const ANOMALY_TYPES = Object.keys(en.labels.anomalyType) as AnomalyType[];

/** The severity in words on a tint that ranks it, with a rank glyph; never colour alone. */
export function SeverityBadge({ severity }: { severity: AnomalySeverity }) {
  const { t } = useI18n();
  return (
    <JudgementChip rank={severityRank(severity)}>{t.labels.severity[severity]}</JudgementChip>
  );
}

/** A read-only sample (audit or batch) included with demo sessions. */
export function SampleBadge({ title }: { title?: string }) {
  const { t } = useI18n();
  return (
    <ProvenanceTag tone="highlight" title={title ?? t.labels.sampleTitle}>
      {t.labels.sample}
    </ProvenanceTag>
  );
}

/** Where an audit job is: a glyph and a word. */
export function AuditStatusMark({ status }: { status: AuditJobStatus }) {
  const { t } = useI18n();
  return <StatusMark state={lifecycleOf(status)}>{t.labels.status[status]}</StatusMark>;
}
