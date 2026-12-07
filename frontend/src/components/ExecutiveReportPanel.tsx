import { useEffect, useId, useRef, useState } from "react";

import { formattersFor } from "../i18n/format";
import { useI18n } from "../i18n/I18nProvider";
import { describeError } from "../services/describeError";
import type {
  ExecutiveKeyPattern,
  ExecutiveRemediationPriority,
  ExecutiveReportResponse,
} from "../types/audit";
import { Breakable, SEVERITIES, SeverityBadge } from "./auditLabels";
import { JudgementChip } from "./ui/Badges";
import type { Rank } from "./ui/Badges";
import { buttonClass } from "./ui/controls";
import { KeyFigure } from "./ui/KeyFigure";
import { Panel } from "./ui/Surface";

/** Fetches a job's executive report; `force` regenerates it (rate limited on the server). */
export type ExecutiveReportLoader = (
  jobId: string,
  options: { force: boolean },
) => Promise<ExecutiveReportResponse>;

export interface ExecutiveReportPanelProps {
  jobId: string;
  /** Keep it stable (useCallback): a new function reloads the report. */
  loadReport: ExecutiveReportLoader;
}

/** Urgency is a judgement too: the same chip and rank bars as severity. */
const PRIORITY_RANK: Record<ExecutiveRemediationPriority, Rank> = {
  IMMEDIATE: 3,
  SHORT_TERM: 2,
  MEDIUM_TERM: 1,
};

/**
 * English money: `$143,000.00`, `€1,250.50`, `−$75.00` (a true minus); a code Intl rejects is
 * shown after the amount instead. Components use `format.currency` from `useI18n()`.
 */
export function formatMoney(amount: number, currency: string): string {
  return formattersFor("en").currency(amount, currency);
}

/** The settled first load of one (job, attempt). */
interface Outcome {
  key: string;
  report: ExecutiveReportResponse | null;
  /** The caught error, worded at render time so it follows a language switch. */
  error: { error: unknown } | null;
}

/** One job's latest regeneration; kept per job, so switching jobs never mixes them up. */
interface Regeneration {
  pending: boolean;
  error: { error: unknown } | null;
  done: boolean;
}

function generatedAtMs(report: ExecutiveReportResponse | null): number {
  return report === null ? Number.NEGATIVE_INFINITY : Date.parse(report.generated_at);
}

/** A reply never replaces a newer report of the same load (e.g. a regeneration). */
function keepNewest(previous: Outcome | null, next: Outcome): Outcome {
  if (
    previous?.key === next.key &&
    previous.report !== null &&
    next.report !== null &&
    generatedAtMs(previous.report) > generatedAtMs(next.report)
  ) {
    return previous;
  }
  return next;
}

/**
 * The executive report of a completed audit: the server's cached report, or a new one written
 * on first request, with an on-demand regeneration.
 */
export function ExecutiveReportPanel({ jobId, loadReport }: ExecutiveReportPanelProps) {
  const headingId = useId();
  const { t } = useI18n();
  const [attempt, setAttempt] = useState(0);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [regenerations, setRegenerations] = useState<Record<string, Regeneration>>({});
  const shown = useRef({ jobId, key: "" });
  const key = `${jobId}:${String(attempt)}`;

  useEffect(() => {
    shown.current = { jobId, key };
    let active = true;
    loadReport(jobId, { force: false }).then(
      (report) => {
        if (active) {
          setOutcome((previous) => keepNewest(previous, { key, report, error: null }));
        }
      },
      (error: unknown) => {
        if (active) {
          setOutcome((previous) =>
            keepNewest(previous, { key, report: null, error: { error } }),
          );
        }
      },
    );
    return () => {
      active = false;
    };
  }, [jobId, key, loadReport]);

  const settled = outcome?.key === key ? outcome : null;
  const report = settled?.report ?? null;
  const regeneration = regenerations[jobId] ?? null;
  const regenerating = regeneration?.pending ?? false;

  function track(id: string, next: Regeneration) {
    setRegenerations((previous) => ({ ...previous, [id]: next }));
  }

  function regenerate() {
    if (regenerating) {
      return;
    }
    const requestedFor = jobId;
    track(requestedFor, { pending: true, error: null, done: false });
    loadReport(requestedFor, { force: true }).then(
      (fresh) => {
        const current = shown.current;
        if (current.jobId === requestedFor) {
          setOutcome((previous) =>
            keepNewest(previous, { key: current.key, report: fresh, error: null }),
          );
        }
        track(requestedFor, { pending: false, error: null, done: true });
      },
      (error: unknown) => {
        track(requestedFor, { pending: false, error: { error }, done: false });
      },
    );
  }

  let status = "";
  if (settled === null) {
    status = t.executiveReport.preparing;
  } else if (regenerating) {
    status = t.executiveReport.regeneratingStatus;
  } else if (regeneration?.done === true && report !== null) {
    status = t.executiveReport.regenerated;
  }

  return (
    <Panel aria-labelledby={headingId} className="min-w-0">
      <h4 id={headingId} className="font-display text-h2 font-semibold">
        {t.executiveReport.heading}
      </h4>

      {/* Mounted from the start, so screen readers announce each change of its text. Only the
          first-load message is shown; the button already says when a regeneration runs. */}
      <p
        role="status"
        className={settled === null ? "mt-2 max-w-[65ch] text-prose text-ink-2" : "sr-only"}
      >
        {status}
      </p>

      {settled?.error != null && (
        <div className="mt-2">
          <p role="alert" className="max-w-[65ch] font-medium text-error">
            {describeError(settled.error.error, t)}
          </p>
          <button
            type="button"
            onClick={() => {
              setAttempt((count) => count + 1);
            }}
            className={`mt-3 ${SECONDARY_BUTTON}`}
          >
            {t.executiveReport.tryAgain}
          </button>
        </div>
      )}

      {report !== null && (
        <ReportBody
          report={report}
          regenerating={regenerating}
          regenerationError={
            regeneration?.error == null ? null : describeError(regeneration.error.error, t)
          }
          onRegenerate={regenerate}
        />
      )}
    </Panel>
  );
}

const SECONDARY_BUTTON = buttonClass({ variant: "secondary" });

interface ReportBodyProps {
  report: ExecutiveReportResponse;
  regenerating: boolean;
  regenerationError: string | null;
  onRegenerate: () => void;
}

function ReportBody({ report, regenerating, regenerationError, onRegenerate }: ReportBodyProps) {
  const exposureId = useId();
  const severityId = useId();
  const patternsId = useId();
  const stepsId = useId();
  const { t, format } = useI18n();
  const generatedAt = format.generatedAt(report.generated_at);

  return (
    <>
      <div className="mt-3 grid gap-6 md:grid-cols-[minmax(0,1fr)_16rem] md:gap-8">
        <p className="max-w-[65ch] text-prose">{report.executive_summary}</p>

        {/* The exposure is the view's carried total: a serif figure over a double rule. */}
        <div
          role="group"
          aria-labelledby={exposureId}
          className="self-start md:border-l md:border-rule md:pl-6"
        >
          <p id={exposureId} className="text-label text-ink-3">
            {t.executiveReport.exposure}
          </p>
          {report.exposure_column === null ? (
            <p className="mt-1 text-ui text-ink-2">{t.executiveReport.noExposure}</p>
          ) : (
            <>
              <KeyFigure
                className="mt-1"
                value={format.currency(
                  report.total_calculated_financial_exposure,
                  report.exposure_currency,
                )}
              />
              <p className="mt-2 text-ui text-ink-2 [overflow-wrap:anywhere]">
                {t.executiveReport.exposureFromBefore}{" "}
                <span className="font-medium text-ink">
                  <Breakable text={report.exposure_column} />
                </span>
                {t.executiveReport.exposureFromAfter}
              </p>
            </>
          )}
        </div>
      </div>

      <div className="mt-5">
        <p id={severityId} className="text-label font-medium text-ink-3">
          {t.workspace.bySeverity}
        </p>
        <ul aria-labelledby={severityId} className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
          {SEVERITIES.map((level) => (
            <li key={level} className="inline-flex items-center gap-2 text-ui tabular-nums">
              <SeverityBadge severity={level} />
              {format.count(report.severity_breakdown[level])}
            </li>
          ))}
        </ul>
      </div>

      <h5 id={patternsId} className="mt-8 font-display text-h3 font-semibold">
        {t.executiveReport.patterns}
      </h5>
      {report.key_patterns.length === 0 ? (
        <p className="mt-2 max-w-[65ch] text-prose text-ink-2">{t.executiveReport.noPatterns}</p>
      ) : (
        <ul aria-labelledby={patternsId} className="mt-3 divide-y divide-rule border-y border-rule">
          {report.key_patterns.map((pattern, index) => (
            // Patterns have no id; their order in one report never changes.
            <PatternItem key={index} pattern={pattern} />
          ))}
        </ul>
      )}

      <h5 id={stepsId} className="mt-8 font-display text-h3 font-semibold">
        {t.executiveReport.plan}
      </h5>
      {/* A real sequence, ordered by urgency, so it keeps its numbers. */}
      <ol
        aria-labelledby={stepsId}
        className="mt-3 max-w-[70ch] list-decimal space-y-3 pl-6 marker:font-display marker:text-ink-3"
      >
        {report.priority_remediation_actions.map((step, index) => (
          <li key={index} className="pl-1">
            <JudgementChip rank={PRIORITY_RANK[step.priority]} className="mr-2">
              {t.executiveReport.priority[step.priority]}
            </JudgementChip>
            <span className="font-medium">{step.control_area}</span>
            <p className="mt-1 text-prose text-ink-2">{step.action}</p>
          </li>
        ))}
      </ol>

      <div className="mt-8 flex flex-wrap items-start justify-between gap-x-6 gap-y-3 border-t border-rule pt-4">
        <p className="max-w-[60ch] text-ui text-ink-3">
          {report.is_fallback
            ? t.executiveReport.fallbackCredit(generatedAt)
            : t.executiveReport.modelCredit(report.model_name, generatedAt)}{" "}
          {t.executiveReport.computed}
        </p>
        <div>
          <button
            type="button"
            aria-disabled={regenerating}
            onClick={onRegenerate}
            className={SECONDARY_BUTTON}
          >
            {regenerating ? t.executiveReport.regenerating : t.executiveReport.regenerate}
          </button>
        </div>
      </div>
      {regenerationError !== null && (
        <p role="alert" className="mt-3 max-w-[65ch] font-medium text-error">
          {regenerationError}
        </p>
      )}
    </>
  );
}

function PatternItem({ pattern }: { pattern: ExecutiveKeyPattern }) {
  const { t, format } = useI18n();
  return (
    <li className="py-4">
      <h6 className="text-prose font-semibold">{pattern.headline}</h6>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui text-ink-2">
        <SeverityBadge severity={pattern.severity} />
        <span>{t.labels.anomalyType[pattern.anomaly_type]}</span>
        <span className="tabular-nums">
          {t.labels.findings(pattern.anomaly_count, format.count(pattern.anomaly_count))}
        </span>
      </p>
      <p className="mt-2 max-w-[65ch] text-prose">{pattern.narrative}</p>
      <dl className="mt-2 grid max-w-[65ch] grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-ui">
        {pattern.affected_columns.length > 0 && (
          <>
            <dt className="text-ink-3">{t.executiveReport.patternColumns}</dt>
            <dd className="[overflow-wrap:anywhere]">{pattern.affected_columns.join(", ")}</dd>
          </>
        )}
        <dt className="text-ink-3">{t.executiveReport.patternRisk}</dt>
        <dd>{pattern.financial_risk_impact}</dd>
      </dl>
    </li>
  );
}
