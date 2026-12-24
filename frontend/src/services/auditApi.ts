import { ApiError, requestJson, requestResponse } from "./authApi";
import type {
  AnomalySeverity,
  AnomalyType,
  AuditExportSignedUrlResponse,
  AuditJobListResponse,
  AuditJobResponse,
  AuditReportResponse,
  ExecutiveReportResponse,
  ProseLanguage,
} from "../types/audit";
import { API_BASE_URL } from "../types/auth";

const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
// A 25 MB upload on a slow connection takes far longer than a JSON call.
const UPLOAD_TIMEOUT_MS = 120_000;
// A generation may wait for a report slot, then try Vertex AI three times (35 s each, plus
// backoff): about 106.5 s before the deterministic fallback.
const EXECUTIVE_REPORT_TIMEOUT_MS = 150_000;
// The first export of a large audit re-reads the spreadsheet and builds the workbook.
const EXPORT_TIMEOUT_MS = 120_000;
// Long enough for every browser to have started reading the blob before it is released.
const OBJECT_URL_LIFETIME_MS = 10_000;
const EXPORT_SUFFIX = "_audit_report.xlsx";
const MALFORMED_EXPORT_MESSAGE = "The export could not be started. Please try again.";

/**
 * Uploads a .csv or .xlsx spreadsheet and queues its audit (202 with the PENDING job).
 * Call it through `authorizedRequest` so an expired access token is renewed once.
 */
export function uploadAuditSpreadsheet(
  accessToken: string,
  file: File,
  keyColumns?: string | null,
): Promise<AuditJobResponse> {
  const form = new FormData();
  form.append("file", file);
  const keys = keyColumns?.trim() ?? "";
  if (keys !== "") {
    form.append("key_columns", keys);
  }
  // No Content-Type header: the browser adds multipart/form-data with its boundary.
  return requestJson<AuditJobResponse>(
    AUDITS_URL,
    { method: "POST", headers: { Authorization: `Bearer ${accessToken}` }, body: form },
    UPLOAD_TIMEOUT_MS,
  );
}

function authorized(accessToken: string): RequestInit {
  return { method: "GET", headers: { Authorization: `Bearer ${accessToken}` } };
}

function jobUrl(jobId: string): string {
  return `${AUDITS_URL}/${encodeURIComponent(jobId)}`;
}

/** The user's audit jobs, newest first (demo sessions also get the sample audits). */
export function listAuditJobs(accessToken: string): Promise<AuditJobListResponse> {
  return requestJson<AuditJobListResponse>(AUDITS_URL, authorized(accessToken));
}

/** Lightweight status poll for one job; 404 `AUDIT_JOB_NOT_FOUND` if it is not the user's. */
export function getAuditJobStatus(accessToken: string, jobId: string): Promise<AuditJobResponse> {
  return requestJson<AuditJobResponse>(jobUrl(jobId), authorized(accessToken));
}

export interface AuditReportQuery {
  anomalyType?: AnomalyType | null;
  severity?: AnomalySeverity | null;
  /** 1 to 1,000; the server defaults to 100. */
  limit?: number;
  offset?: number;
}

/** The full report with one page of findings, filtered by type and severity when given. */
export function getAuditJobReport(
  accessToken: string,
  jobId: string,
  { anomalyType, severity, limit, offset }: AuditReportQuery = {},
): Promise<AuditReportResponse> {
  const query = new URLSearchParams();
  if (anomalyType != null) {
    query.set("anomaly_type", anomalyType);
  }
  if (severity != null) {
    query.set("severity", severity);
  }
  if (limit !== undefined) {
    query.set("limit", String(limit));
  }
  if (offset !== undefined) {
    query.set("offset", String(offset));
  }
  const encoded = query.toString();
  const search = encoded === "" ? "" : `?${encoded}`;
  return requestJson<AuditReportResponse>(
    `${jobUrl(jobId)}/report${search}`,
    authorized(accessToken),
  );
}

export interface ExecutiveReportOptions {
  /** Regenerate even when a report is cached; counts toward the 10/hour generation limit. */
  force?: boolean;
  /** Each language has its own cached report; the server defaults to "en". */
  language?: ProseLanguage;
}

/**
 * The executive report of a COMPLETED job: the cached one, or a new one generated on first
 * request. 409 `AUDIT_JOB_NOT_COMPLETED` while the audit runs; 429 `AUDIT_REPORT_RATE_LIMITED`
 * (with Retry-After) when a generation is refused.
 */
export function getExecutiveReport(
  accessToken: string,
  jobId: string,
  { force = false, language = "en" }: ExecutiveReportOptions = {},
): Promise<ExecutiveReportResponse> {
  const query = new URLSearchParams();
  if (force) {
    query.set("force", "true");
  }
  if (language !== "en") {
    query.set("language", language);
  }
  const encoded = query.toString();
  const search = encoded === "" ? "" : `?${encoded}`;
  return requestJson<ExecutiveReportResponse>(
    `${jobUrl(jobId)}/executive-report${search}`,
    authorized(accessToken),
    EXECUTIVE_REPORT_TIMEOUT_MS,
  );
}

/** The export's name when the response does not carry one: `<stem>_audit_report.xlsx`. */
export function auditExportFilename(filename: string): string {
  const dot = filename.lastIndexOf(".");
  const stem = (dot === -1 ? filename : filename.slice(0, dot)).trim();
  return `${stem === "" ? "spreadsheet" : stem}${EXPORT_SUFFIX}`;
}

function attachmentFilename(response: Response): string | null {
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition) ?? /filename=([^;]+)/.exec(disposition);
  const name = match?.[1]?.trim() ?? "";
  return name === "" ? null : name;
}

function isJsonResponse(response: Response): boolean {
  const mediaType = response.headers.get("Content-Type")?.split(";")[0]?.trim().toLowerCase();
  return mediaType === "application/json";
}

function isSignedUrlResponse(value: unknown): value is AuditExportSignedUrlResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const { download_url: url, filename } = value as Record<string, unknown>;
  if (typeof url !== "string" || typeof filename !== "string" || filename === "") {
    return false;
  }
  // Only an absolute web URL may become a link's href (never javascript:, data: or relative).
  try {
    const { protocol } = new URL(url);
    return protocol === "https:" || protocol === "http:";
  } catch {
    return false;
  }
}

function clickDownloadLink(href: string, filename: string): void {
  const link = document.createElement("a");
  link.href = href;
  link.download = filename;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

/**
 * Downloads the highlighted Excel workbook of a COMPLETED job and hands it to the browser as a
 * file. Locally the API streams the workbook itself (200, binary); in production it answers
 * 200 JSON with a one-minute signed storage URL, which the browser downloads directly: no second
 * fetch, so the access token never reaches storage and the bucket needs no CORS. A streamed
 * workbook is named by its Content-Disposition, else `fallbackFilename`. Rejects with
 * `ApiError` (409 `AUDIT_JOB_NOT_COMPLETED`, 404, ...) without downloading anything.
 */
export async function downloadAuditExport(
  accessToken: string,
  jobId: string,
  fallbackFilename: string,
): Promise<void> {
  const response = await requestResponse(
    `${jobUrl(jobId)}/export`,
    authorized(accessToken),
    EXPORT_TIMEOUT_MS,
  );
  if (isJsonResponse(response)) {
    const body: unknown = await response.json().catch(() => null);
    if (!isSignedUrlResponse(body)) {
      throw new ApiError(response.status, MALFORMED_EXPORT_MESSAGE, null, null, "malformed_export");
    }
    clickDownloadLink(body.download_url, body.filename);
    return;
  }
  const blob = await response.blob();
  const href = URL.createObjectURL(blob);
  clickDownloadLink(href, attachmentFilename(response) ?? fallbackFilename);
  setTimeout(() => {
    URL.revokeObjectURL(href);
  }, OBJECT_URL_LIFETIME_MS);
}
