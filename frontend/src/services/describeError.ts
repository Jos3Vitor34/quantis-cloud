import { ApiError } from "./authApi";

const GENERIC_ERROR = "Something went wrong. Please try again.";
// The API's rate-limit message ends with this; a concrete wait time replaces it.
const GENERIC_RETRY_SUFFIX = /\s*Try again later\.?\s*$/i;

/** User-facing text for a failed API call. */
export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return GENERIC_ERROR;
  }
  if (error.status === 429 && error.retryAfterSeconds !== null) {
    const minutes = Math.max(1, Math.ceil(error.retryAfterSeconds / 60));
    const message = error.message.replace(GENERIC_RETRY_SUFFIX, "");
    return `${message} Try again in about ${String(minutes)} ${minutes === 1 ? "minute" : "minutes"}.`;
  }
  return error.message;
}
