import { requestJson } from "./authApi";
import type {
  AnomalySeverity,
  AnomalyType,
  AuditJobListResponse,
  AuditJobResponse,
  AuditReportResponse,
  ExecutiveReportResponse,
} from "../types/audit";
import { API_BASE_URL } from "../types/auth";

const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
// A 25 MB upload on a slow connection takes far longer than a JSON call.
const UPLOAD_TIMEOUT_MS = 120_000;
// A generation may wait for the worker slot and retry Vertex AI three times (15 s each).
const EXECUTIVE_REPORT_TIMEOUT_MS = 120_000;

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
}

/**
 * The executive report of a COMPLETED job: the cached one, or a new one generated on first
 * request. 409 `AUDIT_JOB_NOT_COMPLETED` while the audit runs; 429 `AUDIT_REPORT_RATE_LIMITED`
 * (with Retry-After) when a generation is refused.
 */
export function getExecutiveReport(
  accessToken: string,
  jobId: string,
  { force = false }: ExecutiveReportOptions = {},
): Promise<ExecutiveReportResponse> {
  const search = force ? "?force=true" : "";
  return requestJson<ExecutiveReportResponse>(
    `${jobUrl(jobId)}/executive-report${search}`,
    authorized(accessToken),
    EXECUTIVE_REPORT_TIMEOUT_MS,
  );
}
