import { requestJson } from "./authApi";
import type { AuditJobResponse } from "../types/audit";
import { API_BASE_URL } from "../types/auth";

const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
// A 25 MB upload on a slow connection takes far longer than a JSON call.
const UPLOAD_TIMEOUT_MS = 120_000;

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
