import { useEffect, useId, useRef, useState } from "react";

import { describeError } from "../services/describeError";
import type {
  ExecutiveKeyPattern,
  ExecutiveRemediationPriority,
  ExecutiveReportResponse,
} from "../types/audit";
import {
  ANOMALY_TYPE_LABELS,
  Breakable,
  SEVERITIES,
  SeverityBadge,
  formatCount,
} from "./auditLabels";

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

const PRIORITY_LABELS: Record<ExecutiveRemediationPriority, string> = {
  IMMEDIATE: "Immediately",
  SHORT_TERM: "Short term",
  MEDIUM_TERM: "Medium term",
};

const PRIORITY_STYLES: Record<ExecutiveRemediationPriority, string> = {
  IMMEDIATE: "bg-alarm text-error",
  SHORT_TERM: "bg-flag text-ink",
  MEDIUM_TERM: "bg-white text-ink ring-1 ring-inset ring-rule",
};

const GENERATED_AT_FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

/** `$143,000.00`, `€1,250.50`; a code Intl rejects is shown after the amount instead. */
export function formatMoney(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      currencyDisplay: "narrowSymbol",
    }).format(amount);
  } catch {
    const plain = new Intl.NumberFormat("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(amount);
    return `${plain} ${currency}`;
  }
}

/** The settled first load of one (job, attempt). */
interface Outcome {
  key: string;
  report: ExecutiveReportResponse | null;
  error: string | null;
}

/** One job's latest regeneration; kept per job, so switching jobs never mixes them up. */
interface Regeneration {
  pending: boolean;
  error: string | null;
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
            keepNewest(previous, { key, report: null, error: describeError(error) }),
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
        track(requestedFor, { pending: false, error: describeError(error), done: false });
      },
    );
  }

  let status = "";
  if (settled === null) {
    status = "Preparing the executive summary… Writing a new one can take up to a minute.";
  } else if (regenerating) {
    status = "Regenerating the report…";
  } else if (regeneration?.done === true && report !== null) {
    status = "Report regenerated.";
  }

  return (
    <section aria-labelledby={headingId} className="min-w-0">
      <h3 id={headingId} className="font-display text-xl font-semibold">
        Executive summary
      </h3>

      {/* Mounted from the start, so screen readers announce each change of its text. Only the
          first-load message is shown; the button already says when a regeneration runs. */}
      <p role="status" className={settled === null ? "mt-2 max-w-[65ch]" : "sr-only"}>
        {status}
      </p>

      {settled?.error != null && (
        <div className="mt-2">
          <p role="alert" className="max-w-[65ch] font-medium text-error">
            {settled.error}
          </p>
          <button
            type="button"
            onClick={() => {
              setAttempt((count) => count + 1);
            }}
            className={`mt-3 ${SECONDARY_BUTTON}`}
          >
            Try again
          </button>
        </div>
      )}

      {report !== null && (
        <ReportBody
          report={report}
          regenerating={regenerating}
          regenerationError={regeneration?.error ?? null}
          onRegenerate={regenerate}
        />
      )}
    </section>
  );
}

const SECONDARY_BUTTON =
  "rounded-md border border-ink/40 bg-white px-4 py-2 text-sm font-medium hover:border-pen hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70 aria-disabled:hover:border-ink/40 aria-disabled:hover:text-ink";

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
  const generatedAt = `${GENERATED_AT_FORMAT.format(new Date(report.generated_at))} UTC`;

  return (
    <>
      <div className="mt-3 grid gap-6 md:grid-cols-[minmax(0,1fr)_15rem] md:gap-10">
        <p className="max-w-[65ch] leading-relaxed">{report.executive_summary}</p>

        {/* The exposure is set like a ledger's carried total: figure over a double rule. */}
        <div
          role="group"
          aria-labelledby={exposureId}
          className="self-start md:border-l md:border-rule md:pl-6"
        >
          <p id={exposureId} className="text-sm">
            Calculated financial exposure
          </p>
          {report.exposure_column === null ? (
            <p className="mt-1 text-sm leading-relaxed">
              No monetary column was found, so no exposure is calculated.
            </p>
          ) : (
            <>
              <p className="mt-1 inline-block border-b-4 border-double border-ink pb-0.5 font-display text-3xl tabular-nums [overflow-wrap:anywhere]">
                {formatMoney(report.total_calculated_financial_exposure, report.exposure_currency)}
              </p>
              <p className="mt-2 text-sm leading-relaxed [overflow-wrap:anywhere]">
                From statistical outliers in the{" "}
                <span className="font-medium">
                  <Breakable text={report.exposure_column} />
                </span>{" "}
                column.
              </p>
            </>
          )}
        </div>
      </div>

      <div className="mt-5">
        <p id={severityId} className="text-sm font-medium">
          Findings by severity
        </p>
        <ul aria-labelledby={severityId} className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
          {SEVERITIES.map((level) => (
            <li key={level} className="inline-flex items-center gap-2 tabular-nums">
              <SeverityBadge severity={level} />
              {formatCount(report.severity_breakdown[level])}
            </li>
          ))}
        </ul>
      </div>

      <h4 id={patternsId} className="mt-8 font-display text-lg font-semibold">
        Risk patterns
      </h4>
      {report.key_patterns.length === 0 ? (
        <p className="mt-2 max-w-[65ch]">No risk patterns to report.</p>
      ) : (
        <ul aria-labelledby={patternsId} className="mt-3 divide-y divide-rule border-y border-rule">
          {report.key_patterns.map((pattern, index) => (
            // Patterns have no id; their order in one report never changes.
            <PatternItem key={index} pattern={pattern} />
          ))}
        </ul>
      )}

      <h4 id={stepsId} className="mt-8 font-display text-lg font-semibold">
        Remediation plan
      </h4>
      <ol
        aria-labelledby={stepsId}
        className="mt-3 max-w-[70ch] list-decimal space-y-3 pl-6 marker:font-display marker:text-ink/70"
      >
        {report.priority_remediation_actions.map((step, index) => (
          <li key={index} className="pl-1">
            <span
              className={`mr-2 inline-block rounded-sm px-1.5 py-0.5 text-xs font-semibold whitespace-nowrap ${PRIORITY_STYLES[step.priority]}`}
            >
              {PRIORITY_LABELS[step.priority]}
            </span>
            <span className="font-medium">{step.control_area}</span>
            <p className="mt-1 leading-relaxed">{step.action}</p>
          </li>
        ))}
      </ol>

      <div className="mt-8 flex flex-wrap items-start justify-between gap-x-6 gap-y-3 border-t border-rule pt-4">
        <p className="max-w-[60ch] text-sm leading-relaxed">
          {report.is_fallback ? (
            <>
              Written by the Quantis rules engine on {generatedAt}, because the AI advisor was
              not available.
            </>
          ) : (
            <>
              Narrative written by {report.model_name} on {generatedAt}.
            </>
          )}{" "}
          The counts, severities and exposure are computed from the audit, not by the model.
        </p>
        <div>
          <button
            type="button"
            aria-disabled={regenerating}
            onClick={onRegenerate}
            className={SECONDARY_BUTTON}
          >
            {regenerating ? "Regenerating…" : "Regenerate report"}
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
  return (
    <li className="py-4">
      <h5 className="font-semibold">{pattern.headline}</h5>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <SeverityBadge severity={pattern.severity} />
        <span>{ANOMALY_TYPE_LABELS[pattern.anomaly_type]}</span>
        <span className="tabular-nums">
          {formatCount(pattern.anomaly_count)} {pattern.anomaly_count === 1 ? "finding" : "findings"}
        </span>
      </p>
      <p className="mt-2 max-w-[65ch] leading-relaxed">{pattern.narrative}</p>
      <dl className="mt-2 grid max-w-[65ch] grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
        {pattern.affected_columns.length > 0 && (
          <>
            <dt className="font-medium">Columns</dt>
            <dd className="[overflow-wrap:anywhere]">{pattern.affected_columns.join(", ")}</dd>
          </>
        )}
        <dt className="font-medium">Risk</dt>
        <dd>{pattern.financial_risk_impact}</dd>
      </dl>
    </li>
  );
}
