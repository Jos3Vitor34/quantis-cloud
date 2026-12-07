import { en } from "../i18n/en";
import type { Messages } from "../i18n/messages";
import { ApiError } from "./authApi";

const SECONDS_PER_MINUTE = 60;

function baseText(error: ApiError, messages: Messages): string {
  if (error.kind !== null) {
    return messages.errors.kinds[error.kind];
  }
  if (error.errorCode === "VALIDATION_ERROR") {
    return messages.errors.validation(error.message);
  }
  const worded = error.errorCode !== null ? messages.errors.codes[error.errorCode] : undefined;
  return worded ?? messages.errors.serverText(error.message);
}

/**
 * User-facing text for a failed API call, in the language of `messages` (English by default).
 * English shows the server's `detail` for codes it does not word itself; Portuguese words every
 * code, since the server writes English.
 */
export function describeError(error: unknown, messages: Messages = en): string {
  if (!(error instanceof ApiError)) {
    return messages.errors.kinds.unexpected;
  }
  const text = baseText(error, messages);
  if (error.status === 429 && error.retryAfterSeconds !== null) {
    const message = text.replace(messages.errors.laterSuffix, "");
    if (error.retryAfterSeconds < SECONDS_PER_MINUTE) {
      const seconds = Math.max(1, Math.ceil(error.retryAfterSeconds));
      return `${message} ${messages.errors.retryInSeconds(seconds)}`;
    }
    const minutes = Math.ceil(error.retryAfterSeconds / SECONDS_PER_MINUTE);
    return `${message} ${messages.errors.retryInMinutes(minutes)}`;
  }
  return text;
}
