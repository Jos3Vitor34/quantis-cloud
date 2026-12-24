import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";

import { useI18n } from "../i18n/I18nProvider";
import { localizeExecutiveReport } from "../i18n/localizeRules";
import { describeError } from "../services/describeError";
import type {
  ExecutiveKeyPattern,
  ExecutiveRemediationPriority,
  ExecutiveReportResponse,
  ProseLanguage,
} from "../types/audit";
import { Breakable, SEVERITIES, SeverityBadge } from "./auditLabels";
import { JudgementChip } from "./ui/Badges";
import type { Rank } from "./ui/Badges";
import { Button } from "./ui/Button";
import { KeyFigure } from "./ui/KeyFigure";
import { SectionIcon } from "./ui/SectionIcon";
import { Panel } from "./ui/Surface";
import { SECTION_IDS } from "./WorkspaceOutline";

/**
 * Fetches a job's executive report in one language; `force` regenerates it (rate limited on the
 * server).
 */
export type ExecutiveReportLoader = (
  jobId: string,
  options: { force: boolean; language: ProseLanguage },
) => Promise<ExecutiveReportResponse>;

export interface ExecutiveReportPanelProps {
  jobId: string;
  /** Keep it stable (useCallback): a new function reloads the report. */
  loadReport: ExecutiveReportLoader;
  /**
   * A sample audit every demo visitor sees. The server keeps its report once the model has written
   * it, so there is nothing to regenerate then.
   */
  shared?: boolean;
  /** When false, renders only the executive summary & exposure; details live in a sub-tab. */
  showDetails?: boolean;
  /** Optional sub-tabs bar rendered directly below the Executive Summary card, above details. */
  tabsBar?: ReactNode;
}

/** Splits an executive narrative into scannable sentence bullets without altering any figures. */
function summarySentences(text: string): string[] {
  const parts = text
    .split(/(?<=[.!?])\s+(?=[A-Z0-9À-Ú])/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
  return parts.length >= 2 ? parts : [];
}

/** Urgency is a judgement too: the same chip and rank bars as severity. */
const PRIORITY_RANK: Record<ExecutiveRemediationPriority, Rank> = {
  IMMEDIATE: 3,
  SHORT_TERM: 2,
  MEDIUM_TERM: 1,
};

/** The settled first load of one (job, language, attempt). */
interface Outcome {
  key: string;
  report: ExecutiveReportResponse | null;
  /** The caught error, worded at render time so it follows a language switch. */
  error: { error: unknown } | null;
}

/**
 * The latest regeneration of one job's report in one language; kept apart, so switching job or
 * language never mixes them up.
 */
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
 * The executive report of a completed audit in the page's language: the server's cached report, or
 * a new one written on first request, with an on-demand regeneration.
 */
export function ExecutiveReportPanel({
  jobId,
  loadReport,
  shared = false,
  showDetails = true,
  tabsBar,
}: ExecutiveReportPanelProps) {
  const headingId = useId();
  const { t, locale } = useI18n();
  const [attempt, setAttempt] = useState(0);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [regenerations, setRegenerations] = useState<Record<string, Regeneration>>({});
  const reportId = `${jobId}:${locale}`;
  const key = `${reportId}:${String(attempt)}`;
  const shown = useRef({ reportId, key: "" });

  useEffect(() => {
    shown.current = { reportId, key };
    let active = true;
    loadReport(jobId, { force: false, language: locale }).then(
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
  }, [jobId, locale, reportId, key, loadReport]);

  const settled = outcome?.key === key ? outcome : null;
  const rawReport = settled?.report ?? null;
  const report = rawReport === null ? null : localizeExecutiveReport(rawReport, locale);
  const regeneration = regenerations[reportId] ?? null;
  const regenerating = regeneration?.pending ?? false;

  function track(id: string, next: Regeneration) {
    setRegenerations((previous) => ({ ...previous, [id]: next }));
  }

  function regenerate() {
    if (regenerating) {
      return;
    }
    const requestedFor = reportId;
    track(requestedFor, { pending: true, error: null, done: false });
    loadReport(jobId, { force: true, language: locale }).then(
      (fresh) => {
        const current = shown.current;
        if (current.reportId === requestedFor) {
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

  const summaryCard = (
    <Panel aria-labelledby={headingId} className="min-w-0">
      <div className="flex items-center gap-2.5">
        <span className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-rule bg-sunken text-pen">
          <SectionIcon name="executive" />
        </span>
        <h4 id={headingId} className="font-display text-h2 font-semibold">
          {t.executiveReport.heading}
        </h4>
      </div>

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
          <Button
            variant="secondary"
            onClick={() => {
              setAttempt((count) => count + 1);
            }}
            className="mt-3"
          >
            {t.executiveReport.tryAgain}
          </Button>
        </div>
      )}

      {report !== null && (
        <ReportBody
          report={report}
          showDetails={tabsBar === undefined && showDetails}
          canRegenerate={!shared || report.is_fallback}
          regenerating={regenerating}
          regenerationError={
            regeneration?.error == null ? null : describeError(regeneration.error.error, t)
          }
          onRegenerate={regenerate}
        />
      )}
    </Panel>
  );

  if (tabsBar === undefined) {
    return summaryCard;
  }

  return (
    <>
      {summaryCard}
      {tabsBar}
      {report !== null && showDetails && (
        <Panel as="div" className="mt-6 min-w-0">
          <ReportDetails report={report} />
        </Panel>
      )}
    </>
  );
}

interface ReportBodyProps {
  report: ExecutiveReportResponse;
  showDetails: boolean;
  canRegenerate: boolean;
  regenerating: boolean;
  regenerationError: string | null;
  onRegenerate: () => void;
}

function ReportDetails({
  report,
  spaced = false,
}: {
  report: ExecutiveReportResponse;
  spaced?: boolean;
}) {
  const patternsId = useId();
  const stepsId = useId();
  const { t } = useI18n();

  return (
    <>
      <h5
        id={SECTION_IDS.patterns}
        aria-labelledby={patternsId}
        className={
          spaced
            ? "mt-8 scroll-mt-20 font-display text-h3 font-semibold"
            : "scroll-mt-20 font-display text-h3 font-semibold"
        }
      >
        <span id={patternsId}>{t.executiveReport.patterns}</span>
      </h5>
      {report.key_patterns.length === 0 ? (
        <p className="mt-2 max-w-[65ch] text-prose text-ink-2">
          {t.executiveReport.noPatterns}
        </p>
      ) : (
        <ul
          aria-labelledby={patternsId}
          className="mt-3 divide-y divide-rule rounded-md border border-rule bg-sunken/30"
        >
          {report.key_patterns.map((pattern, index) => (
            // Patterns have no id; their order in one report never changes.
            <PatternItem key={index} pattern={pattern} defaultOpen={index === 0} />
          ))}
        </ul>
      )}

      <h5
        id={SECTION_IDS.remediation}
        aria-labelledby={stepsId}
        className="mt-8 scroll-mt-20 font-display text-h3 font-semibold"
      >
        <span id={stepsId}>{t.executiveReport.plan}</span>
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
    </>
  );
}

function ReportBody({
  report,
  showDetails,
  canRegenerate,
  regenerating,
  regenerationError,
  onRegenerate,
}: ReportBodyProps) {
  const exposureId = useId();
  const severityId = useId();
  const { t, format } = useI18n();
  const [showFullProse, setShowFullProse] = useState(false);
  const generatedAt = format.generatedAt(report.generated_at);
  const sentences = summarySentences(report.executive_summary);
  const useBullets = sentences.length >= 2 && !showFullProse;

  return (
    <>
      <div className="mt-4 grid gap-6 md:grid-cols-[minmax(0,1fr)_auto] md:gap-8">
        <div className="min-w-0">
          {useBullets ? (
            <ul className="max-w-[65ch] space-y-2 text-prose">
              {sentences.slice(0, 4).map((sentence, index) => (
                <li key={index} className="flex items-start gap-2.5">
                  <span
                    aria-hidden="true"
                    className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-pen"
                  />
                  {/* A flex item does not shrink below its longest word without `min-w-0`. */}
                  <span className="min-w-0">{sentence}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="max-w-[65ch] text-prose">{report.executive_summary}</p>
          )}
          {sentences.length >= 2 && (
            <button
              type="button"
              onClick={() => {
                setShowFullProse((current) => !current);
              }}
              className="mt-3 text-ui font-medium text-pen underline underline-offset-4 hover:text-pen-deep focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
            >
              {showFullProse ? t.navigation.viewSummaryPoints : t.navigation.viewFullNarrative}
            </button>
          )}
        </div>

        {/* The exposure is the view's carried total: a serif figure over a double rule. */}
        <div
          role="group"
          aria-labelledby={exposureId}
          className="self-start md:min-w-[16rem] md:border-l md:border-rule md:pl-6"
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
              <p className="mt-2 max-w-[16rem] text-ui text-ink-2 [overflow-wrap:anywhere]">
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

      {showDetails && <ReportDetails report={report} spaced />}

      <div className="mt-8 flex flex-wrap items-start justify-between gap-x-6 gap-y-3 border-t border-rule pt-4">
        <p className="max-w-[60ch] text-ui text-ink-3">
          {report.is_fallback
            ? t.executiveReport.fallbackCredit(generatedAt)
            : t.executiveReport.modelCredit(report.model_name, generatedAt)}{" "}
          {t.executiveReport.computed}
        </p>
        {canRegenerate && (
          <div>
            <Button variant="secondary" aria-disabled={regenerating} onClick={onRegenerate}>
              {regenerating ? t.executiveReport.regenerating : t.executiveReport.regenerate}
            </Button>
          </div>
        )}
      </div>
      {regenerationError !== null && (
        <p role="alert" className="mt-3 max-w-[65ch] font-medium text-error">
          {regenerationError}
        </p>
      )}
    </>
  );
}

function PatternItem({
  pattern,
  defaultOpen,
}: {
  pattern: ExecutiveKeyPattern;
  defaultOpen: boolean;
}) {
  const { t, format } = useI18n();
  const [open, setOpen] = useState(defaultOpen);
  return (
    <li className="px-4 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h6 className="text-prose font-semibold">{pattern.headline}</h6>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui text-ink-2">
            <SeverityBadge severity={pattern.severity} />
            <span>{t.labels.anomalyType[pattern.anomaly_type]}</span>
            <span className="tabular-nums">
              {t.labels.findings(pattern.anomaly_count, format.count(pattern.anomaly_count))}
            </span>
          </p>
          {!open && (
            <p className="mt-1.5 text-ui text-ink-3">
              <span className="font-medium text-ink-2">{t.executiveReport.patternRisk}</span>{" "}
              {pattern.financial_risk_impact}
            </p>
          )}
        </div>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => {
            setOpen((current) => !current);
          }}
          className="shrink-0 rounded-md border border-rule-strong bg-surface px-2.5 py-1 text-caption font-medium text-ink-2 transition-colors duration-150 hover:border-pen hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
        >
          {open ? t.navigation.hideDetails : t.navigation.showDetails}
        </button>
      </div>
      {open && (
        <div className="mt-3 border-t border-rule/70 pt-3">
          <p className="max-w-[65ch] text-prose">{pattern.narrative}</p>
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
        </div>
      )}
    </li>
  );
}
