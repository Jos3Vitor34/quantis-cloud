import type { ErrorCode } from "../types/auth";

/**
 * The English dictionary: the source of the `Messages` type. Values are the interface's own
 * text, verbatim; anything that carries a value or a plural is a function.
 */
export const en = {
  language: {
    groupLabel: "Language",
    english: "English",
    portuguese: "Português (Brasil)",
    englishShort: "EN",
    portugueseShort: "PT",
  },
  errors: {
    /** Failures the frontend detects itself (`ApiError.kind`). */
    kinds: {
      network: "Unable to reach the server. Check your connection and try again.",
      timeout: "The server is taking too long to respond. Try again in a moment.",
      unexpected: "Something went wrong. Please try again.",
      malformed_export: "The export could not be started. Please try again.",
      session_ended: "Your session has ended. Sign in again.",
    },
    /** Codes the UI words itself; English shows the server's `detail` for the others. */
    codes: {
      AUDIT_JOB_NOT_COMPLETED:
        "The executive report and Excel export are available once the audit has completed.",
      AUDIT_REPORT_RATE_LIMITED: "You have generated too many executive reports. Try again later.",
      BATCH_EVALUATION_NOT_FOUND: "This batch evaluation could not be found.",
      BATCH_EVALUATION_RATE_LIMITED:
        "You have submitted too many transaction batches. Try again later.",
    } as Partial<Record<ErrorCode, string>>,
    /** A 422's text, given the server's `detail`. */
    validation: (detail: string): string => detail,
    /** A code without its own text, given the server's `detail`. */
    serverText: (detail: string): string => detail,
    /** The rate-limit messages end with this; a concrete wait replaces it. */
    laterSuffix: /\s*Try again later\.?\s*$/i,
    retryInSeconds: (seconds: number): string =>
      `Try again in ${String(seconds)} ${seconds === 1 ? "second" : "seconds"}.`,
    retryInMinutes: (minutes: number): string =>
      `Try again in about ${String(minutes)} ${minutes === 1 ? "minute" : "minutes"}.`,
  },
};
