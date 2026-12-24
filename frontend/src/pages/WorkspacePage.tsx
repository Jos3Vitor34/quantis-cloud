import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Navigate } from "react-router-dom";

import { AccountSecurityNotices, AccountSecurityPanel } from "../components/AccountSecurityPanel";
import { AnomalyTable } from "../components/AnomalyTable";
import type { AnomalyFilters } from "../components/AnomalyTable";
import { AuditUploadForm } from "../components/AuditUploadForm";
import { BatchAnomalyPanel } from "../components/BatchAnomalyPanel";
import {
  AuditStatusMark,
  Breakable,
  SampleBadge,
  SEVERITIES,
  SeverityBadge,
} from "../components/auditLabels";
import { BenfordChart } from "../components/BenfordChart";
import { DemoSessionBanner } from "../components/DemoSessionBanner";
import { LanguageSwitch } from "../components/LanguageSwitch";
import { ThemeSwitch } from "../components/ThemeSwitch";
import { SECTION_IDS, WorkspaceOutline } from "../components/WorkspaceOutline";
import type { WorkspaceModule } from "../components/WorkspaceOutline";
import { ExecutiveReportPanel } from "../components/ExecutiveReportPanel";
import type { ExecutiveReportLoader } from "../components/ExecutiveReportPanel";
import { Button } from "../components/ui/Button";
import { RAIL_HEADING, RAIL_ITEM } from "../components/ui/controls";
import { cx } from "../components/ui/cx";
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
import { RevealOnScroll } from "../components/ui/RevealOnScroll";
import { ScrollProgress } from "../components/ui/ScrollProgress";
import { SectionIcon } from "../components/ui/SectionIcon";
import { SlideOver } from "../components/ui/SlideOver";
import { Inset, Panel, Skeleton } from "../components/ui/Surface";
import { useAuth } from "../context/AuthContext";
import { useAttempt } from "../hooks/useAttempt";
import type { Formatters } from "../i18n/format";
import { useI18n } from "../i18n/I18nProvider";
import type { Messages } from "../i18n/messages";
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

const HEADER_ACTION =
  "shrink-0 text-ui text-ink-2 underline underline-offset-4 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70";

const POLL_INTERVAL_MS = 1_500;
// After a failed check the wait doubles, up to this.
const MAX_POLL_BACKOFF_MS = 30_000;
// Audits take under a minute (SC-002); a job still running after this is stuck, and polling it
// forever would keep the database and an API instance awake.
const POLL_GIVE_UP_MS = 5 * 60_000;
const PAGE_SIZE = 25;
const NO_FILTERS: AnomalyFilters = { anomalyType: null, severity: null };
const ACTIVE_STATUSES: ReadonlySet<AuditJobStatus> = new Set(["PENDING", "PROCESSING"]);

/** A failed request, kept as data and worded at render time so it follows a language switch. */
interface Failure {
  error: unknown;
}

function failureText(prefix: string, failure: Failure, t: Messages): string {
  return `${prefix} ${describeError(failure.error, t)}`;
}

function formatNumber(value: number | null, format: Formatters): string {
  return value === null ? "–" : format.decimal(value);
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
  const { t, format } = useI18n();
  return (
    <nav aria-labelledby={headingId} className="pb-2">
      <h3 id={headingId} className={RAIL_HEADING}>
        {t.workspace.auditsNav}
      </h3>
      {error !== null && (
        <p role="alert" className="px-4 pb-2 text-ui font-medium text-error">
          {error}
        </p>
      )}
      {error === null && jobs === null && (
        <p className="px-4 pb-2 text-ui text-ink-2">{t.workspace.loadingAudits}</p>
      )}
      {jobs?.length === 0 && (
        <p className="px-4 pb-2 text-ui text-ink-2">{t.workspace.noAudits}</p>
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
                        {t.labels.findings(job.anomaly_count, format.count(job.anomaly_count))}
                      </span>
                    )}
                    <span className="text-ink-3">{format.date(job.created_at)}</span>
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

const SEVERITY_BAR_CLASS = {
  CRITICAL: "bg-error",
  HIGH: "bg-alarm border-r border-error/30",
  MEDIUM: "bg-flag",
  LOW: "bg-rule-strong",
} as const;

function SeverityCounts({ summary }: { summary: AuditMetadataSummary }) {
  const { t, format } = useI18n();
  const present = SEVERITIES.filter((level) => (summary.anomaly_counts_by_severity[level] ?? 0) > 0);
  if (present.length === 0) {
    return null;
  }
  const total = present.reduce(
    (sum, level) => sum + (summary.anomaly_counts_by_severity[level] ?? 0),
    0,
  );
  return (
    <div className="mt-5">
      <p className="text-label font-medium text-ink-3">{t.workspace.bySeverity}</p>
      <div
        aria-hidden="true"
        className="mt-2 flex h-2.5 w-full overflow-hidden rounded-full border border-rule bg-sunken"
      >
        {present.map((level) => {
          const count = summary.anomaly_counts_by_severity[level] ?? 0;
          const pct = total > 0 ? (count / total) * 100 : 0;
          return (
            <div
              key={level}
              className={`${SEVERITY_BAR_CLASS[level]} h-full transition-[width] duration-500 ease-out`}
              style={{ width: `${String(pct)}%` }}
            />
          );
        })}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-2">
        {present.map((level) => (
          <li key={level} className="inline-flex items-center gap-2 text-ui tabular-nums">
            <SeverityBadge severity={level} />
            {format.count(summary.anomaly_counts_by_severity[level] ?? 0)}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ColumnTable({ columns }: { columns: ColumnProfile[] }) {
  const { t, format } = useI18n();
  return (
    <TableRegion label={t.workspace.columnTableLabel} className="mt-3">
      <DataTable
        caption={t.workspace.columnTableCaption}
        density="compact"
        className="min-w-[40rem]"
      >
        <thead>
          <tr>
            <HeaderCell>{t.workspace.colColumn}</HeaderCell>
            <HeaderCell>{t.workspace.colType}</HeaderCell>
            <HeaderCell numeric>{t.workspace.colMissing}</HeaderCell>
            <HeaderCell numeric>{t.workspace.colDistinct}</HeaderCell>
            <HeaderCell numeric>{t.workspace.colMedian}</HeaderCell>
            <HeaderCell numeric>{t.workspace.colMin}</HeaderCell>
            <HeaderCell numeric>{t.workspace.colMax}</HeaderCell>
          </tr>
        </thead>
        <tbody>
          {columns.map((column) => (
            <Row key={column.name}>
              <RowHeaderCell className="break-words">
                <Breakable text={column.name} />
              </RowHeaderCell>
              <Cell className="text-ink-2">
                {t.labels.columnType[column.inferred_type]}
              </Cell>
              <Cell numeric>
                {column.missing_count === 0
                  ? "0"
                  : `${format.count(column.missing_count)} (${format.percent(column.missing_ratio)})`}
              </Cell>
              <Cell numeric>{format.count(column.unique_count)}</Cell>
              <Cell numeric>{formatNumber(column.median, format)}</Cell>
              <Cell numeric>{formatNumber(column.min_value, format)}</Cell>
              <Cell numeric>{formatNumber(column.max_value, format)}</Cell>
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
  const { t } = useI18n();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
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
          setError({ error: failure });
        }
      },
    );
  }

  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      <Button variant="primary" aria-disabled={pending} onClick={start}>
        {pending ? t.workspace.exportPending : t.workspace.exportButton}
      </Button>
      <p className="max-w-[40ch] text-label text-ink-3 sm:text-right">{t.workspace.exportHint}</p>
      {error !== null && (
        <p role="alert" className="max-w-[40ch] text-ui font-medium text-error sm:text-right">
          {describeError(error.error, t)}
        </p>
      )}
    </div>
  );
}

type AuditDetailTab = "risks" | "benford" | "findings";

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
  activeTab: AuditDetailTab;
  onTabChange: (tab: AuditDetailTab) => void;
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
  activeTab,
  onTabChange,
}: ReportViewProps) {
  const headingId = useId();
  const { t, format } = useI18n();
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
              {t.workspace.uploaded(format.date(job.created_at))}
            </span>
          </p>
        </div>
        {job.status === "COMPLETED" && (
          <ExportWorkbookButton key={job.id} job={job} download={downloadExport} />
        )}
      </header>

      {/* One live region for the whole lifecycle, so the change to complete or failed is read out. */}
      <div role="status" aria-label={t.workspace.statusRegion}>
        {ACTIVE_STATUSES.has(job.status) && (
          <div className="mt-6">
            <p className="font-medium">
              {job.status === "PENDING" ? t.workspace.pending : t.workspace.running}
            </p>
            <p className="mt-1 max-w-[60ch] text-ink-2">
              {pollStopped ? t.workspace.pollStopped : t.workspace.polling}
            </p>
          </div>
        )}
        {job.status === "COMPLETED" && (
          <p className="sr-only">
            {t.workspace.complete(
              t.labels.findings(job.anomaly_count, format.count(job.anomaly_count)),
            )}
          </p>
        )}
        {job.status === "FAILED" && (
          <div className="mt-6">
            <p className="font-medium text-error">{t.workspace.failed}</p>
            <p className="mt-1 max-w-[60ch] text-ink-2">
              {job.error_message ?? t.workspace.noReason}
            </p>
          </div>
        )}
      </div>

      {ACTIVE_STATUSES.has(job.status) && pollStopped && (
        <Button variant="secondary" onClick={onCheckAgain} className="mt-3">
          {t.workspace.checkAgain}
        </Button>
      )}

      {error !== null && (
        <p role="alert" className="mt-4 max-w-[60ch] font-medium text-error">
          {error}
        </p>
      )}

      {job.status === "COMPLETED" && report === null && error === null && (
        <div className="mt-6 space-y-3">
          <p className="text-ui text-ink-2">{t.workspace.loadingReport}</p>
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      )}

      {job.status === "COMPLETED" && report !== null && (
        <>
          <Panel id={SECTION_IDS.overview} as="div" className="mt-6 scroll-mt-20">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
              <Figure term={t.workspace.rows} value={format.count(job.row_count ?? 0)} />
              <Figure term={t.workspace.columns} value={format.count(job.column_count ?? 0)} />
              <Figure term={t.workspace.findings} value={format.count(job.anomaly_count)} />
              <Figure term={t.workspace.format} value={job.file_format} />
            </dl>
            {summary !== null && (
              <>
                <SeverityCounts summary={summary} />
                <p className="mt-4 max-w-[70ch] text-ui text-ink-2">
                  {summary.sheet_name !== null && t.workspace.auditedSheet(summary.sheet_name)}
                  {summary.key_columns_used.length > 0
                    ? t.workspace.keyColumns(summary.key_columns_used.join(", "))
                    : t.workspace.noKeyColumns}
                  {summary.total_detected_anomalies > summary.persisted_anomaly_count &&
                    t.workspace.keeps(
                      format.count(summary.persisted_anomaly_count),
                      format.count(summary.total_detected_anomalies),
                    )}
                </p>
              </>
            )}
          </Panel>

          {(() => {
            const subTabsBar = (
              <div
                role="tablist"
                aria-label={t.navigation.auditSectionsLabel}
                className="relative z-10 mt-6 flex flex-wrap items-center gap-1.5 rounded-lg border border-rule bg-surface p-1.5 shadow-control"
              >
                {(
                  [
                    {
                      id: "risks" as const,
                      icon: "executive" as const,
                      label: t.navigation.risksAndRemediation,
                    },
                    {
                      id: "benford" as const,
                      icon: "benford" as const,
                      label: t.navigation.benfordTab,
                    },
                    {
                      id: "findings" as const,
                      icon: "findings" as const,
                      label: `${t.navigation.findingsAndColumns} (${format.count(report.total_anomalies)})`,
                    },
                  ] as const
                ).map((tab) => {
                  const selected = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      onClick={() => {
                        onTabChange(tab.id);
                      }}
                      className={cx(
                        "inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-ui font-medium transition-[color,background-color,box-shadow] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen",
                        selected
                          ? "bg-pen-tint text-pen shadow-control"
                          : "text-ink-2 hover:bg-sunken hover:text-ink",
                      )}
                    >
                      <SectionIcon name={tab.icon} className="h-4 w-4" />
                      <span>{tab.label}</span>
                    </button>
                  );
                })}
              </div>
            );

            if (summary !== null) {
              return (
                <div id={SECTION_IDS.executive} className="mt-6 scroll-mt-20">
                  <ExecutiveReportPanel
                    jobId={job.id}
                    loadReport={loadExecutiveReport}
                    shared={job.is_sample}
                    showDetails={activeTab === "risks"}
                    tabsBar={subTabsBar}
                  />
                </div>
              );
            }
            return subTabsBar;
          })()}

          {summary !== null && activeTab === "benford" && (
            <div id={SECTION_IDS.benford} className="mt-6 scroll-mt-20">
              <RevealOnScroll>
                <Panel as="div">
                  <div className="flex items-center gap-2.5">
                    <span className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-rule bg-sunken text-pen">
                      <SectionIcon name="benford" />
                    </span>
                    <h4 className="font-display text-h2 font-semibold">
                      {t.workspace.benfordHeading}
                    </h4>
                  </div>
                  <p className="mt-2 max-w-[65ch] text-ui text-ink-2">
                    {t.workspace.benfordIntro}
                  </p>
                  <div className="mt-5 space-y-8">
                    {tested.map((analysis) => (
                      <BenfordChart key={analysis.column_name} analysis={analysis} />
                    ))}
                  </div>
                  {tested.length === 0 && (
                    <p className="mt-4 text-prose">{t.workspace.benfordNone}</p>
                  )}
                  {untested.length > 0 && (
                    <p className="mt-4 max-w-[65ch] text-ui text-ink-3">
                      {t.workspace.benfordUntested(
                        untested.map((analysis) => analysis.column_name).join(", "),
                      )}
                    </p>
                  )}
                </Panel>
              </RevealOnScroll>
            </div>
          )}

          {activeTab === "findings" && (
            <>
              <div id={SECTION_IDS.findings} className="mt-6 scroll-mt-20">
                <RevealOnScroll>
                  <Panel as="div">
                    <div className="flex items-center gap-2.5">
                      <span className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-rule bg-sunken text-pen">
                        <SectionIcon name="findings" />
                      </span>
                      <h4 className="font-display text-h2 font-semibold">
                        {t.workspace.findingsHeading}
                      </h4>
                    </div>
                    <div className="mt-4">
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
                  </Panel>
                </RevealOnScroll>
              </div>

              {summary !== null && (
                <div id={SECTION_IDS.columns} className="mt-6 scroll-mt-20">
                  <RevealOnScroll>
                    <Panel as="div">
                      <div className="flex items-center gap-2.5">
                        <span className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-rule bg-sunken text-pen">
                          <SectionIcon name="columns" />
                        </span>
                        <h4 className="font-display text-h2 font-semibold">
                          {t.workspace.columnsHeading}
                        </h4>
                      </div>
                      <ColumnTable columns={summary.columns} />
                    </Panel>
                  </RevealOnScroll>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

interface LoadedReport {
  key: string;
  jobId: string;
  report: AuditReportResponse | null;
  error: Failure | null;
}

/** Job list, live status polling and the selected job's report. */
function AuditWorkspace({
  isDemo,
  activeTab,
  onTabChange,
}: {
  isDemo: boolean;
  activeTab: AuditDetailTab;
  onTabChange: (tab: AuditDetailTab) => void;
}) {
  const { authorizedRequest } = useAuth();
  const { t } = useI18n();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [jobs, setJobs] = useState<AuditJobResponse[] | null>(null);
  const [listError, setListError] = useState<Failure | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filters, setFilters] = useState<AnomalyFilters>(NO_FILTERS);
  const [offset, setOffset] = useState(0);
  const [loaded, setLoaded] = useState<LoadedReport | null>(null);
  const [pollError, setPollError] = useState<Failure | null>(null);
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
          setListError({ error });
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
          setPollError({ error });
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
            error: { error },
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
  const reportFailure = shown?.key === currentKey ? shown.error : null;
  const reportError =
    pollError !== null
      ? failureText(t.workspace.statusFailed, pollError, t)
      : reportFailure !== null
        ? failureText(t.workspace.reportFailed, reportFailure, t)
        : null;

  return (
    <>
      <MasterDetail
        title={t.workspace.auditsTitle}
        description={t.workspace.auditsDescription}
        rail={
          <>
            <div className="border-b border-rule p-3">
              <Button
                variant="primary"
                block
                onClick={() => {
                  setDrawerOpen(true);
                }}
              >
                {t.navigation.newAudit}
              </Button>
            </div>
            <JobList
              jobs={jobs}
              error={listError === null ? null : failureText(t.workspace.listFailed, listError, t)}
              selectedId={selectedId}
              onSelect={select}
            />
          </>
        }
      >
        {selectedJob === null ? (
          <Inset className="text-ui text-ink-2">{t.workspace.selectPrompt}</Inset>
        ) : (
          <ReportView
            job={selectedJob}
            report={shown?.report ?? null}
            loading={reportLoading}
            error={reportError}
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
            activeTab={activeTab}
            onTabChange={onTabChange}
          />
        )}
      </MasterDetail>

      <SlideOver
        open={drawerOpen}
        title={t.upload.heading}
        closeLabel={t.navigation.closeDialog}
        onClose={() => {
          setDrawerOpen(false);
        }}
      >
        <AuditUploadForm
          isDemo={isDemo}
          onUploaded={(job) => {
            handleUploaded(job);
            setDrawerOpen(false);
          }}
        />
      </SlideOver>
    </>
  );
}

/** Landing page after sign-in: upload, audit list with live status, and reports. */
export function WorkspacePage() {
  const { session, sessionEnd, signOut, signOutAll: endEverySession, changePassword } = useAuth();
  const { t } = useI18n();
  const [signingOut, setSigningOut] = useState(false);
  const [securityOpen, setSecurityOpen] = useState(false);
  const passwordChange = useAttempt(changePassword);
  const signOutAll = useAttempt(endEverySession);
  const [activeModule, setActiveModule] = useState<WorkspaceModule>("audits");
  const [auditTab, setAuditTab] = useState<AuditDetailTab>("risks");

  // The user asked to go, so the sign-in form does not open, whatever `sessionEnd` says: a request
  // refused while they sign out everywhere would blame another device for it.
  const leaving = signingOut || signOutAll.pending || signOutAll.outcome?.done === true;

  if (session === null) {
    // Nor for a demo that ended: its visitor has no password to type.
    const requireAuth = !leaving && sessionEnd !== "demo_ended";
    return <Navigate to="/" replace state={requireAuth ? { requireAuth } : undefined} />;
  }

  function handleOutlineNavigate(sectionId: string) {
    if (sectionId === SECTION_IDS.benford) {
      setAuditTab("benford");
    } else if (sectionId === SECTION_IDS.findings || sectionId === SECTION_IDS.columns) {
      setAuditTab("findings");
    } else if (sectionId === SECTION_IDS.patterns || sectionId === SECTION_IDS.remediation) {
      setAuditTab("risks");
    }
  }

  const idleLabel = session.user.is_demo ? t.banner.endDemo : t.banner.signOut;
  const busyLabel = session.user.is_demo ? t.banner.endingDemo : t.banner.signingOut;

  function handleSignOut() {
    if (leaving) {
      return;
    }
    // No reset afterwards: signing out always ends the session, which leaves this page.
    setSigningOut(true);
    void signOut();
  }

  return (
    <>
      <ScrollProgress />
      {session.user.is_demo && <DemoSessionBanner startedAt={session.user.created_at} />}
      <header className="sticky top-0 z-20 border-b border-rule/80 bg-surface/85 px-4 backdrop-blur-md transition-colors duration-200 sm:px-6">
        <div className={`${PAGE_WIDTH} flex min-h-12 flex-wrap items-center justify-end gap-x-3 gap-y-2 py-2`}>
          <p className="mr-auto font-display text-h3 font-semibold">Quantis Cloud</p>
          <div className="flex items-center gap-3">
            <ThemeSwitch />
            <LanguageSwitch />
          </div>
          {/* A second group, so a phone breaks the header between them and not inside one. */}
          <div className="flex items-center gap-3">
            {!session.user.is_demo && (
              <button
                type="button"
                onClick={() => {
                  setSecurityOpen(true);
                }}
                className={HEADER_ACTION}
              >
                {t.accountSecurity.heading}
              </button>
            )}
            <button
              type="button"
              onClick={handleSignOut}
              // aria-disabled instead of `disabled` keeps keyboard focus on the button.
              aria-disabled={leaving}
              aria-busy={leaving}
              className={HEADER_ACTION}
            >
              {leaving ? busyLabel : idleLabel}
            </button>
          </div>
        </div>
        {!securityOpen && (
          <AccountSecurityNotices passwordChange={passwordChange} signOutAll={signOutAll} />
        )}
      </header>
      <main className={`${PAGE_WIDTH} px-4 py-8 sm:px-6`}>
        <h1 className="font-display text-figure font-semibold">
          {session.user.is_demo ? t.workspace.demoHeading : t.workspace.heading}
        </h1>
        <p className="mt-2 max-w-[65ch] text-prose text-ink-2">
          {t.workspace.signedInAs}{" "}
          <span className="font-medium break-all text-ink">{session.user.email}</span>.
          {session.user.is_demo && t.workspace.demoIntro}
        </p>
        {/* Primary module tabs separate Audits and Batches to cut vertical scrolling in half. */}
        <div
          role="tablist"
          aria-label={t.navigation.modulesLabel}
          className="mt-6 flex flex-wrap items-center gap-2 border-b border-rule pb-3"
        >
          {(
            [
              { id: "audits" as const, icon: "overview" as const, label: t.navigation.auditsTab },
              { id: "batches" as const, icon: "batches" as const, label: t.navigation.batchesTab },
            ] as const
          ).map((mod) => {
            const selected = activeModule === mod.id;
            return (
              <button
                key={mod.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => {
                  setActiveModule(mod.id);
                }}
                className={cx(
                  "inline-flex items-center gap-2 rounded-md border px-4 py-2 text-ui font-medium transition-[color,background-color,border-color,box-shadow] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen",
                  selected
                    ? "border-pen bg-pen-tint text-pen shadow-control"
                    : "border-rule bg-surface text-ink-2 hover:border-rule-strong hover:text-ink",
                )}
              >
                <SectionIcon name={mod.icon} />
                <span>{mod.label}</span>
              </button>
            );
          })}
        </div>

        <WorkspaceOutline
          variant="bar"
          activeModule={activeModule}
          activeTabKey={activeModule === "audits" ? auditTab : "batches"}
          onNavigate={handleOutlineNavigate}
        />

        {/* No `items-start` here so the right-hand sticky `<aside>` spans the full row height. */}
        <div className="mt-6 flex gap-8">
          <div className="min-w-0 flex-1">
            {activeModule === "audits" ? (
              <AuditWorkspace
                isDemo={session.user.is_demo}
                activeTab={auditTab}
                onTabChange={setAuditTab}
              />
            ) : (
              <div id={SECTION_IDS.batches} className="scroll-mt-20">
                <BatchAnomalyPanel />
              </div>
            )}
          </div>
          <WorkspaceOutline
            variant="sidebar"
            activeModule={activeModule}
            activeTabKey={activeModule === "audits" ? auditTab : "batches"}
            onNavigate={handleOutlineNavigate}
          />
        </div>
      </main>
      <SlideOver
        open={securityOpen}
        title={t.accountSecurity.heading}
        closeLabel={t.navigation.closeDialog}
        onClose={() => {
          setSecurityOpen(false);
          // What the panel has already shown is not repeated in the page.
          passwordChange.dismiss();
          signOutAll.dismiss();
        }}
      >
        <AccountSecurityPanel passwordChange={passwordChange} signOutAll={signOutAll} />
      </SlideOver>
    </>
  );
}
