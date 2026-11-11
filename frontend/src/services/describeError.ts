import type { ErrorCode } from "../types/auth";
import { ApiError } from "./authApi";

const SECONDS_PER_MINUTE = 60;
const GENERIC_ERROR ="Something went wrong. Please try again.";
// The API's rate-limit message ends with this; a concrete wait time replaces it.
const GENERIC_RETRY_SUFFIX = /\s*Try again later\.?\s*$/i;
// Codes whose text the UI words itself; any other code shows the server's `detail`.
const MESSAGES: Partial<Record<ErrorCode, string>> = {
  AUDIT_JOB_NOT_COMPLETED:
    "The executive report and Excel export are available once the audit has completed.",
  AUDIT_REPORT_RATE_LIMITED: "You have generated too many executive reports. Try again later.",
  BATCH_EVALUATION_NOT_FOUND: "This batch evaluation could not be found.",
  BATCH_EVALUATION_RATE_LIMITED:
    "You have submitted too many transaction batches. Try again later.",
};

/** User-facing text for a failed API call. */
export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return GENERIC_ERROR;
  }
  const text = (error.errorCode !== null ? MESSAGES[error.errorCode] : undefined) ?? error.message;
  if (error.status === 429 && error.retryAfterSeconds !== null) {
    const message = text.replace(GENERIC_RETRY_SUFFIX, "");
    if (error.retryAfterSeconds < SECONDS_PER_MINUTE) {
      const seconds = Math.max(1, Math.ceil(error.retryAfterSeconds));
      return `${message} Try again in ${String(seconds)} ${seconds === 1 ? "second" : "seconds"}.`;
    }
    const minutes = Math.ceil(error.retryAfterSeconds / SECONDS_PER_MINUTE);
    return `${message} Try again in about ${String(minutes)} ${minutes === 1 ? "minute" : "minutes"}.`;
  }
  return text;
}
