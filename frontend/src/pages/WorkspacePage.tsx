import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Navigate } from "react-router-dom";

import { AnomalyTable } from "../components/AnomalyTable";
import type { AnomalyFilters } from "../components/AnomalyTable";
import { AuditUploadForm } from "../components/AuditUploadForm";
import { BatchAnomalyPanel } from "../components/BatchAnomalyPanel";
import {
  AuditStatusMark,
  Breakable,
  formatCount,
  formatPercent,
  SampleBadge,
  SEVERITIES,
  SeverityBadge,
  withTrueMinus,
} from "../components/auditLabels";
import { BenfordChart } from "../components/BenfordChart";
import { DemoSessionBanner } from "../components/DemoSessionBanner";
import { LanguageSwitch } from "../components/LanguageSwitch";
import { ExecutiveReportPanel } from "../components/ExecutiveReportPanel";
import type { ExecutiveReportLoader } from "../components/ExecutiveReportPanel";
import { buttonClass, RAIL_HEADING, RAIL_ITEM } from "../components/ui/controls";
import {
  Cell,
  DataTable,
  HeaderCell,
  Row,
  RowHeaderCell,
  TableRegion,
} from "../components/ui/DataTable";
import { PAGE_WIDTH } from "../components/ui/layout";
import { MasterDetail } from "../components/ui/MasterDetail";
import { Inset, Panel } from "../components/ui/Surface";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import {
  auditExportFilename,
  downloadAuditExport,
  getAuditJobReport,
  getAuditJobStatus,
  getExecutiveReport,
  listAuditJobs,
} from "../services/auditApi";
import { describeError } from "../services/describeError";
import type {
  AuditJobResponse,
  AuditJobStatus,
  AuditMetadataSummary,
  AuditReportResponse,
  ColumnProfile,
} from "../types/audit";

const POLL_INTERVAL_MS = 1_500;
// After a failed check the wait doubles, up to this.
const MAX_POLL_BACKOFF_MS = 30_000;
// Audits take under a minute (SC-002); a job still running after this is stuck, and polling it
// forever would keep the database and an API instance awake.
const POLL_GIVE_UP_MS = 5 * 60_000;
const PAGE_SIZE = 25;
const NO_FILTERS: AnomalyFilters = { anomalyType: null, severity: null };
const ACTIVE_STATUSES: ReadonlySet<AuditJobStatus> = new Set(["PENDING", "PROCESSING"]);

const dateFormat = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});
const decimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

function formatNumber(value: number | null): string {
  return value === null ? "–" : withTrueMinus(decimal.format(value));
}

/** One report request: which job, which filters, which page. */
function requestKey(jobId: string, filters: AnomalyFilters, offset: number): string {
  return JSON.stringify([jobId, filters.anomalyType, filters.severity, offset]);
}

/** Keeps uploads the server list does not have yet in front of it (newest first). */
function mergeJobs(
  listed: AuditJobResponse[],
  current: AuditJobResponse[] | null,
): AuditJobResponse[] {
  const known = new Set(listed.map((job) => job.id));
  return [...(current ?? []).filter((job) => !known.has(job.id)), ...listed];
}

function JobList({
  jobs,
  error,
  selectedId,
  onSelect,
}: {
  jobs: AuditJobResponse[] | null;
  error: string | null;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const headingId = useId();
  return (
    <nav aria-labelledby={headingId} className="pb-2">
      <h3 id={headingId} className={RAIL_HEADING}>
        Audits
      </h3>
      {error !== null && (
        <p role="alert" className="px-4 pb-2 text-ui font-medium text-error">
          {error}
        </p>
      )}
      {error === null && jobs === null && (
        <p className="px-4 pb-2 text-ui text-ink-2">Loading your audits…</p>
      )}
      {jobs?.length === 0 && (
        <p className="px-4 pb-2 text-ui text-ink-2">
          No audits yet. Upload a spreadsheet to start one.
        </p>
      )}
      {jobs !== null && jobs.length > 0 && (
        <ul>
          {jobs.map((job) => {
            const selected = job.id === selectedId;
            return (
              <li key={job.id}>
                <button
                  type="button"
                  aria-current={selected ? "true" : undefined}
                  onClick={() => {
                    onSelect(job.id);
                  }}
                  className={RAIL_ITEM}
                >
                  <span className="block text-ui font-medium [overflow-wrap:anywhere]">
                    <Breakable text={job.filename} />
                  </span>
                  <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-label">
                    {job.is_sample && <SampleBadge />}
                    <AuditStatusMark status={job.status} />
                    {job.status === "COMPLETED" && (
                      <span className="text-ink-2 tabular-nums">
                        {formatCount(job.anomaly_count)}{" "}
                        {job.anomaly_count === 1 ? "finding" : "findings"}
                      </span>
                    )}
                    <span className="text-ink-3">{dateFormat.format(new Date(job.created_at))}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </nav>
  );
}

function Figure({ term, value }: { term: string; value: string }) {
  return (
    <div>
      <dt className="text-label text-ink-3">{term}</dt>
      <dd className="mt-1 font-display text-h2 tabular-nums lining-nums">{value}</dd>
    </div>
  );
}

function SeverityCounts({ summary }: { summary: AuditMetadataSummary }) {
  const present = SEVERITIES.filter((level) => (summary.anomaly_counts_by_severity[level] ?? 0) > 0);
  if (present.length === 0) {
    return null;
  }
  return (
    <div className="mt-5">
      <p className="text-label font-medium text-ink-3">Findings by severity</p>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
        {present.map((level) => (
          <li key={level} className="inline-flex items-center gap-2 text-ui tabular-nums">
            <SeverityBadge severity={level} />
            {formatCount(summary.anomaly_counts_by_severity[level] ?? 0)}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ColumnTable({ columns }: { columns: ColumnProfile[] }) {
  return (
    <TableRegion label="Column profile table" className="mt-3">
      <DataTable caption="Column profile" density="compact" className="min-w-[40rem]">
        <thead>
          <tr>
            <HeaderCell>Column</HeaderCell>
            <HeaderCell>Type</HeaderCell>
            <HeaderCell numeric>Missing</HeaderCell>
            <HeaderCell numeric>Distinct</HeaderCell>
            <HeaderCell numeric>Median</HeaderCell>
            <HeaderCell numeric>Min</HeaderCell>
            <HeaderCell numeric>Max</HeaderCell>
          </tr>
        </thead>
        <tbody>
          {columns.map((column) => (
            <Row key={column.name}>
              <RowHeaderCell className="break-words">
                <Breakable text={column.name} />
              </RowHeaderCell>
              <Cell className="text-ink-2 capitalize">{column.inferred_type.toLowerCase()}</Cell>
              <Cell numeric>
                {column.missing_count === 0
                  ? "0"
                  : `${formatCount(column.missing_count)} (${formatPercent(column.missing_ratio)})`}
              </Cell>
              <Cell numeric>{formatCount(column.unique_count)}</Cell>
              <Cell numeric>{formatNumber(column.median)}</Cell>
              <Cell numeric>{formatNumber(column.min_value)}</Cell>
              <Cell numeric>{formatNumber(column.max_value)}</Cell>
            </Row>
          ))}
        </tbody>
      </DataTable>
    </TableRegion>
  );
}

type ExportDownloader = (job: AuditJobResponse) => Promise<void>;

/** "Download Highlighted Excel (.xlsx)" for a completed audit, with its busy and error states. */
function ExportWorkbookButton({
  job,
  download,
}: {
  job: AuditJobResponse;
  download: ExportDownloader;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  function start() {
    if (pending) {
      return;
    }
    setPending(true);
    setError(null);
    download(job).then(
      () => {
        if (mounted.current) {
          setPending(false);
        }
      },
      (failure: unknown) => {
        if (mounted.current) {
          setPending(false);
          setError(describeError(failure));
        }
      },
    );
  }

  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      <button
        type="button"
        aria-disabled={pending}
        onClick={start}
        className={buttonClass({ variant: "primary" })}
      >
        {pending ? "Preparing the workbook…" : "Download Highlighted Excel (.xlsx)"}
      </button>
      <p className="max-w-[40ch] text-label text-ink-3 sm:text-right">
        A workpaper for offline review: KPI dashboard, the data grid with flagged cells
        highlighted and annotated, and the findings log.
      </p>
      {error !== null && (
        <p role="alert" className="max-w-[40ch] text-ui font-medium text-error sm:text-right">
          {error}
        </p>
      )}
    </div>
  );
}

interface ReportViewProps {
  job: AuditJobResponse;
  report: AuditReportResponse | null;
  loading: boolean;
  error: string | null;
  /** Polling gave up on a job that is still running. */
  pollStopped: boolean;
  onCheckAgain: () => void;
  filters: AnomalyFilters;
  onFilterChange: (next: AnomalyFilters) => void;
  onPageChange: (offset: number) => void;
  loadExecutiveReport: ExecutiveReportLoader;
  downloadExport: ExportDownloader;
}

function ReportView({
  job,
  report,
  loading,
  error,
  pollStopped,
  onCheckAgain,
  filters,
  onFilterChange,
  onPageChange,
  loadExecutiveReport,
  downloadExport,
}: ReportViewProps) {
  const headingId = useId();
  const summary = report?.metadata_summary ?? null;
  const tested = summary?.benford_analyses.filter((analysis) => analysis.eligible) ?? [];
  const untested = summary?.benford_analyses.filter((analysis) => !analysis.eligible) ?? [];

  return (
    <section aria-labelledby={headingId} className="min-w-0">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
        <div className="min-w-0">
          <h3 id={headingId} className="font-display text-h1 font-semibold [overflow-wrap:anywhere]">
            <Breakable text={job.filename} />
          </h3>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui text-ink-2">
            <AuditStatusMark status={job.status} />
            {job.is_sample && <SampleBadge />}
            <span className="text-ink-3">
              Uploaded {dateFormat.format(new Date(job.created_at))}
            </span>
          </p>
        </div>
        {job.status === "COMPLETED" && (
          <ExportWorkbookButton key={job.id} job={job} download={downloadExport} />
        )}
      </header>

      {/* One live region for the whole lifecycle, so the change to complete or failed is read out. */}
      <div role="status" aria-label="Audit status">
        {ACTIVE_STATUSES.has(job.status) && (
          <div className="mt-6">
            <p className="font-medium">
              {job.status === "PENDING" ? "The audit is pending." : "The audit is running."}
            </p>
            <p className="mt-1 max-w-[60ch] text-ink-2">
              {pollStopped
                ? "It is taking longer than expected, so this page stopped checking."
                : "This page checks for results every few seconds."}
            </p>
          </div>
        )}
        {job.status === "COMPLETED" && (
          <p className="sr-only">
            The audit is complete. {formatCount(job.anomaly_count)}{" "}
            {job.anomaly_count === 1 ? "finding" : "findings"}.
          </p>
        )}
        {job.status === "FAILED" && (
          <div className="mt-6">
            <p className="font-medium text-error">The audit failed.</p>
            <p className="mt-1 max-w-[60ch] text-ink-2">
              {job.error_message ?? "No reason was recorded."}
            </p>
          </div>
        )}
      </div>

      {ACTIVE_STATUSES.has(job.status) && pollStopped && (
        <button
          type="button"
          onClick={onCheckAgain}
          className={`mt-3 ${buttonClass({ variant: "secondary" })}`}
        >
          Check again
        </button>
      )}

      {error !== null && (
        <p role="alert" className="mt-4 max-w-[60ch] font-medium text-error">
          {error}
        </p>
      )}

      {job.status === "COMPLETED" && report === null && error === null && (
        <p className="mt-6 text-ink-2">Loading the report…</p>
      )}

      {job.status === "COMPLETED" && report !== null && (
        <>
          <Panel as="div" className="mt-6">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
              <Figure term="Rows" value={formatCount(job.row_count ?? 0)} />
              <Figure term="Columns" value={formatCount(job.column_count ?? 0)} />
              <Figure term="Findings" value={formatCount(job.anomaly_count)} />
              <Figure term="Format" value={job.file_format} />
            </dl>
            {summary !== null && (
              <>
                <SeverityCounts summary={summary} />
                <p className="mt-4 max-w-[70ch] text-ui text-ink-2">
                  {summary.sheet_name !== null && <>Audited sheet: {summary.sheet_name}. </>}
                  {summary.key_columns_used.length > 0
                    ? `Duplicates matched on ${summary.key_columns_used.join(", ")}.`
                    : "No key columns were found, so only exact duplicates were checked."}
                  {summary.total_detected_anomalies > summary.persisted_anomaly_count &&
                    ` The report keeps the ${formatCount(summary.persisted_anomaly_count)} most severe of ${formatCount(summary.total_detected_anomalies)} findings.`}
                </p>
              </>
            )}
          </Panel>

          {summary !== null && (
            <>
              <div className="mt-6">
                <ExecutiveReportPanel jobId={job.id} loadReport={loadExecutiveReport} />
              </div>

              <Panel as="div" className="mt-6">
                <h4 className="font-display text-h2 font-semibold">Benford&rsquo;s Law</h4>
                <p className="mt-1 max-w-[65ch] text-ui text-ink-2">
                  In natural financial data about 30% of amounts start with a 1 and under 5% with
                  a 9. A large gap from that pattern can point to invented or manipulated figures.
                </p>
                <div className="mt-5 space-y-8">
                  {tested.map((analysis) => (
                    <BenfordChart key={analysis.column_name} analysis={analysis} />
                  ))}
                </div>
                {tested.length === 0 && (
                  <p className="mt-4 text-prose">No numeric column had enough values to test.</p>
                )}
                {untested.length > 0 && (
                  <p className="mt-4 max-w-[65ch] text-ui text-ink-3">
                    Not tested (too few positive values, or an ID, date or sequence column):{" "}
                    {untested.map((analysis) => analysis.column_name).join(", ")}.
                  </p>
                )}
              </Panel>

              <h4 className="mt-8 font-display text-h2 font-semibold">Columns</h4>
              <ColumnTable columns={summary.columns} />
            </>
          )}

          <h4 className="mt-8 font-display text-h2 font-semibold">Findings</h4>
          <div className="mt-3">
            <AnomalyTable
              anomalies={report.anomalies}
              total={report.total_anomalies}
              limit={report.limit}
              offset={report.offset}
              anomalyType={filters.anomalyType}
              severity={filters.severity}
              onFilterChange={onFilterChange}
              onPageChange={onPageChange}
              busy={loading}
            />
          </div>
        </>
      )}
    </section>
  );
}

interface LoadedReport {
  key: string;
  jobId: string;
  report: AuditReportResponse | null;
  error: string | null;
}

/** Job list, live status polling and the selected job's report. */
function AuditWorkspace({ isDemo }: { isDemo: boolean }) {
  const { authorizedRequest } = useAuth();
  const [jobs, setJobs] = useState<AuditJobResponse[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filters, setFilters] = useState<AnomalyFilters>(NO_FILTERS);
  const [offset, setOffset] = useState(0);
  const [loaded, setLoaded] = useState<LoadedReport | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  // Bumped after every status reply, so polling continues while the status is unchanged.
  const [pollCount, setPollCount] = useState(0);
  // Failed checks in a row: each one doubles the wait before the next.
  const [pollFailures, setPollFailures] = useState(0);
  const [pollStopped, setPollStopped] = useState(false);
  // Set by "Check again": the next check runs at once instead of after the interval.
  const [checkNow, setCheckNow] = useState(false);
  const [pageHidden, setPageHidden] = useState(() => document.visibilityState === "hidden");
  // When polling of the current job began; null until the next check is scheduled.
  const pollStartedAt = useRef<number | null>(null);

  const selectedJob = jobs?.find((job) => job.id === selectedId) ?? null;
  const selectedStatus = selectedJob?.status ?? null;
  const completed = selectedStatus === "COMPLETED";
  const currentKey = selectedId === null ? null : requestKey(selectedId, filters, offset);

  useEffect(() => {
    let cancelled = false;
    authorizedRequest(listAuditJobs).then(
      (list) => {
        if (cancelled) {
          return;
        }
        setJobs((current) => mergeJobs(list.items, current));
        // The newest job first: the user's latest upload, or the newest sample audit.
        setSelectedId((current) => current ?? list.items[0]?.id ?? null);
      },
      (error: unknown) => {
        if (!cancelled) {
          setListError(`Your audits could not be loaded. ${describeError(error)}`);
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [authorizedRequest]);

  useEffect(() => {
    // A hidden tab does not poll (browsers would still wake it about once a minute).
    function handleVisibilityChange() {
      const hidden = document.visibilityState === "hidden";
      if (!hidden) {
        pollStartedAt.current = null; // the give-up clock restarts when the user comes back
      }
      setPageHidden(hidden);
    }
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, []);

  useEffect(() => {
    if (
      selectedId === null ||
      selectedStatus === null ||
      !ACTIVE_STATUSES.has(selectedStatus) ||
      pageHidden ||
      pollStopped
    ) {
      return;
    }
    let cancelled = false;
    pollStartedAt.current ??= Date.now();
    const startedAt = pollStartedAt.current;
    const delay = checkNow
      ? 0
      : Math.min(POLL_INTERVAL_MS * 2 ** pollFailures, MAX_POLL_BACKOFF_MS);
    const timer = setTimeout(() => {
      if (Date.now() - startedAt > POLL_GIVE_UP_MS) {
        setPollStopped(true);
        return;
      }
      authorizedRequest((token) => getAuditJobStatus(token, selectedId)).then(
        (next) => {
          if (cancelled) {
            return;
          }
          if (!ACTIVE_STATUSES.has(next.status)) {
            pollStartedAt.current = null;
          }
          setJobs((current) => current?.map((job) => (job.id === next.id ? next : job)) ?? null);
          setPollError(null);
          setPollFailures(0);
          setCheckNow(false);
          setPollCount((count) => count + 1);
        },
        (error: unknown) => {
          if (cancelled) {
            return;
          }
          // Keep trying with a growing wait: one network blip must not end polling.
          setPollError(`The audit status could not be refreshed. ${describeError(error)}`);
          setPollFailures((failures) => failures + 1);
          setCheckNow(false);
          setPollCount((count) => count + 1);
        },
      );
    }, delay);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [
    authorizedRequest,
    selectedId,
    selectedStatus,
    pollCount,
    pollFailures,
    pageHidden,
    pollStopped,
    checkNow,
  ]);

  useEffect(() => {
    if (selectedId === null || currentKey === null || !completed) {
      return;
    }
    let cancelled = false;
    authorizedRequest((token) =>
      getAuditJobReport(token, selectedId, { ...filters, limit: PAGE_SIZE, offset }),
    ).then(
      (report) => {
        if (!cancelled) {
          setLoaded({ key: currentKey, jobId: selectedId, report, error: null });
        }
      },
      (error: unknown) => {
        if (!cancelled) {
          setLoaded({
            key: currentKey,
            jobId: selectedId,
            report: null,
            error: `The report could not be loaded. ${describeError(error)}`,
          });
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [authorizedRequest, selectedId, completed, filters, offset, currentKey]);

  /** Start polling the selected job afresh: no failures, a new give-up clock. */
  const restartPolling = useCallback(() => {
    pollStartedAt.current = null;
    setPollError(null);
    setPollFailures(0);
    setPollStopped(false);
    setCheckNow(false);
  }, []);

  /** "Check again" after polling gave up: restart polling and check at once. */
  const checkAgain = useCallback(() => {
    restartPolling();
    setCheckNow(true);
  }, [restartPolling]);

  const select = useCallback(
    (id: string) => {
      setSelectedId(id);
      setFilters(NO_FILTERS);
      setOffset(0);
      restartPolling();
    },
    [restartPolling],
  );

  const loadExecutiveReport = useCallback<ExecutiveReportLoader>(
    (jobId, { force }) => authorizedRequest((token) => getExecutiveReport(token, jobId, { force })),
    [authorizedRequest],
  );

  const downloadExport = useCallback<ExportDownloader>(
    (job) =>
      authorizedRequest((token) =>
        downloadAuditExport(token, job.id, auditExportFilename(job.filename)),
      ),
    [authorizedRequest],
  );

  const handleUploaded = useCallback(
    (job: AuditJobResponse) => {
      setJobs((current) => [job, ...(current ?? []).filter((known) => known.id !== job.id)]);
      select(job.id);
    },
    [select],
  );

  // A report stays on screen while the next page or filter loads, but never another job's.
  const shown = loaded !== null && loaded.jobId === selectedId ? loaded : null;
  const reportLoading = completed && shown?.key !== currentKey;

  return (
    <MasterDetail
      title="Spreadsheet audits"
      description="Upload a ledger or export, then read its findings, Benford test and executive summary."
      rail={
        <>
          <JobList jobs={jobs} error={listError} selectedId={selectedId} onSelect={select} />
          <AuditUploadForm isDemo={isDemo} onUploaded={handleUploaded} />
        </>
      }
    >
      {selectedJob === null ? (
        <Inset className="text-ui text-ink-2">
          The report of the audit you select appears here.
        </Inset>
      ) : (
        <ReportView
            job={selectedJob}
            report={shown?.report ?? null}
            loading={reportLoading}
            error={pollError ?? (shown?.key === currentKey ? shown.error : null)}
            pollStopped={pollStopped}
            onCheckAgain={checkAgain}
            filters={filters}
            onFilterChange={(next) => {
              setFilters(next);
              setOffset(0);
            }}
            onPageChange={setOffset}
            loadExecutiveReport={loadExecutiveReport}
            downloadExport={downloadExport}
          />
      )}
    </MasterDetail>
  );
}

/** Landing page after sign-in: upload, audit list with live status, and reports. */
export function WorkspacePage() {
  const { session, signOut } = useAuth();
  const { t } = useI18n();
  const [signingOut, setSigningOut] = useState(false);

  if (session === null) {
    return <Navigate to="/" replace />;
  }

  const idleLabel = session.user.is_demo ? t.banner.endDemo : t.banner.signOut;
  const busyLabel = session.user.is_demo ? t.banner.endingDemo : t.banner.signingOut;

  function handleSignOut() {
    if (signingOut) {
      return;
    }
    // No reset afterwards: signing out always ends the session, which leaves this page.
    setSigningOut(true);
    void signOut();
  }

  return (
    <>
      {session.user.is_demo && <DemoSessionBanner startedAt={session.user.created_at} />}
      <header className="border-b border-rule bg-surface px-4 sm:px-6">
        <div className={`${PAGE_WIDTH} flex min-h-12 flex-wrap items-center justify-between gap-x-4 gap-y-2 py-2`}>
          <p className="font-display text-h3 font-semibold">Quantis Cloud</p>
          <div className="flex items-center gap-4">
            <LanguageSwitch />
            <button
              type="button"
              onClick={handleSignOut}
              // aria-disabled instead of `disabled` keeps keyboard focus on the button.
              aria-disabled={signingOut}
              aria-busy={signingOut}
              className="shrink-0 text-ui text-ink-2 underline underline-offset-4 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70"
            >
              {signingOut ? busyLabel : idleLabel}
            </button>
          </div>
        </div>
      </header>
      <main className={`${PAGE_WIDTH} px-4 py-8 sm:px-6`}>
        <h1 className="font-display text-figure font-semibold">
          {session.user.is_demo ? "Sample audit workspace" : "Your workspace"}
        </h1>
        <p className="mt-2 max-w-[65ch] text-prose text-ink-2">
          Signed in as <span className="font-medium break-all text-ink">{session.user.email}</span>.
          {session.user.is_demo &&
            " Two sample audits are ready to explore, and you can upload your own spreadsheet."}
        </p>
        <div className="mt-8 space-y-12">
          <AuditWorkspace isDemo={session.user.is_demo} />
          <BatchAnomalyPanel />
        </div>
      </main>
    </>
  );
}
