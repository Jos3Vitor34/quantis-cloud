import { API_BASE_URL } from "../types/auth";
import type {
  ChangePasswordRequest,
  ErrorCode,
  ErrorResponse,
  LogoutRequest,
  MessageResponse,
  RefreshRequest,
  TokenResponse,
  UserLoginRequest,
  UserRegisterRequest,
  UserResponse,
} from "../types/auth";

const AUTH_URL = `${API_BASE_URL}/api/v1/auth`;

// Record<ErrorCode, true> makes the compiler flag this table whenever the contract adds a code.
export const KNOWN_ERROR_CODES: Record<ErrorCode, true> = {
  AUTH_EMAIL_ALREADY_EXISTS: true,
  AUTH_INVALID_CREDENTIALS: true,
  AUTH_TOKEN_INVALID: true,
  AUTH_TOKEN_EXPIRED: true,
  AUTH_TOKEN_REVOKED: true,
  AUTH_DEMO_SESSION_EXPIRED: true,
  AUTH_DEMO_RATE_LIMITED: true,
  AUTH_RATE_LIMITED: true,
  AUTH_DEMO_FORBIDDEN: true,
  AUDIT_FILE_TOO_LARGE: true,
  AUDIT_FILE_INVALID: true,
  AUDIT_JOB_NOT_FOUND: true,
  AUDIT_JOB_NOT_COMPLETED: true,
  AUDIT_RATE_LIMITED: true,
  AUDIT_REPORT_RATE_LIMITED: true,
  AUDIT_EXPORT_RATE_LIMITED: true,
  BATCH_EVALUATION_NOT_FOUND: true,
  BATCH_EVALUATION_RATE_LIMITED: true,
  STORAGE_UNAVAILABLE: true,
  VALIDATION_ERROR: true,
};

const NETWORK_ERROR_MESSAGE = "Unable to reach the server. Check your connection and try again.";
const GENERIC_ERROR_MESSAGE = "Something went wrong. Please try again.";
const TIMEOUT_ERROR_MESSAGE = "The server is taking too long to respond. Try again in a moment.";
const UNCONFIRMED_CHANGE_MESSAGE = "The password change could not be confirmed.";
// Long enough for a Cloud Run + Neon cold start, short enough that the UI never spins forever.
const REQUEST_TIMEOUT_MS = 15_000;

/** Failures the frontend detects itself; `describeError` words them in the active language. */
export type ApiErrorKind =
  | "network"
  | "timeout"
  | "unexpected"
  | "malformed_export"
  | "session_ended"
  | "password_change_unconfirmed";

/** A failed API call. `status` is 0 when the server could not be reached at all. */
export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: ErrorCode | null;
  readonly retryAfterSeconds: number | null;
  readonly kind: ApiErrorKind | null;

  constructor(
    status: number,
    message: string,
    errorCode: ErrorCode | null = null,
    retryAfterSeconds: number | null = null,
    kind: ApiErrorKind | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.retryAfterSeconds = retryAfterSeconds;
    this.kind = kind;
  }
}

function isErrorResponse(value: unknown): value is ErrorResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const { detail, error_code: errorCode } = value as Record<string, unknown>;
  return (
    typeof detail === "string" &&
    typeof errorCode === "string" &&
    Object.hasOwn(KNOWN_ERROR_CODES, errorCode)
  );
}

function parseRetryAfter(response: Response): number | null {
  const seconds = Number.parseInt(response.headers.get("Retry-After") ?? "", 10);
  return Number.isNaN(seconds) ? null : seconds;
}

async function toApiError(response: Response): Promise<ApiError> {
  const retryAfter = parseRetryAfter(response);
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return new ApiError(response.status, GENERIC_ERROR_MESSAGE, null, retryAfter, "unexpected");
  }
  if (!isErrorResponse(body)) {
    return new ApiError(response.status, GENERIC_ERROR_MESSAGE, null, retryAfter, "unexpected");
  }
  return new ApiError(response.status, body.detail, body.error_code, retryAfter);
}

/**
 * Sends a request and returns the successful response unread. HTTP errors (parsed from the
 * `ErrorResponse` envelope), an unreachable server and no answer within `timeoutMs` all
 * reject with `ApiError`.
 */
export async function requestResponse(
  url: string,
  init: RequestInit,
  timeoutMs: number = REQUEST_TIMEOUT_MS,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort();
  }, timeoutMs);
  let response: Response;
  try {
    response = await fetch(url, { ...init, signal: controller.signal });
  } catch {
    throw controller.signal.aborted
      ? new ApiError(0, TIMEOUT_ERROR_MESSAGE, null, null, "timeout")
      : new ApiError(0, NETWORK_ERROR_MESSAGE, null, null, "network");
  } finally {
    clearTimeout(timer);
  }
  if (!response.ok) {
    throw await toApiError(response);
  }
  return response;
}

/** Sends a request and parses the JSON reply; fails like `requestResponse`. */
export async function requestJson<T>(
  url: string,
  init: RequestInit,
  timeoutMs: number = REQUEST_TIMEOUT_MS,
): Promise<T> {
  const response = await requestResponse(url, init, timeoutMs);
  return (await response.json()) as T;
}

function request<T>(path: string, init: RequestInit): Promise<T> {
  return requestJson<T>(`${AUTH_URL}${path}`, init);
}

export function createDemoSession(): Promise<TokenResponse> {
  return request<TokenResponse>("/demo", { method: "POST" });
}

function bearer(accessToken: string): Record<string, string> {
  return { Authorization: `Bearer ${accessToken}` };
}

function postJson<T>(
  path: string,
  body: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
}

/** Creates a standard account. The response carries no tokens: the user signs in afterwards. */
export function registerUser(credentials: UserRegisterRequest): Promise<UserResponse> {
  return postJson<UserResponse>("/register", credentials);
}

export function loginUser(credentials: UserLoginRequest): Promise<TokenResponse> {
  return postJson<TokenResponse>("/login", credentials);
}

/** Trades a refresh token for a new token pair. The old token is revoked: it works only once. */
export function refreshSession(refreshToken: string): Promise<TokenResponse> {
  const body: RefreshRequest = { refresh_token: refreshToken };
  return postJson<TokenResponse>("/refresh", body);
}

/** Revokes the refresh token server-side so the session cannot be renewed any more. */
export function logoutSession(refreshToken: string): Promise<MessageResponse> {
  const body: LogoutRequest = { refresh_token: refreshToken };
  return postJson<MessageResponse>("/logout", body);
}

/** Revokes every access and refresh token of the account, on every device. */
export function logoutAllSessions(accessToken: string): Promise<MessageResponse> {
  return request<MessageResponse>("/logout-all", {
    method: "POST",
    headers: bearer(accessToken),
  });
}

/**
 * Changes the password. Every older token is revoked; the reply holds this device's new ones.
 * Only a 4xx proves that nothing changed. Any other failure (no answer, a 5xx, an unreadable
 * reply) may hide a change that was made, and rejects as `password_change_unconfirmed`.
 */
export async function changePassword(
  accessToken: string,
  change: ChangePasswordRequest,
): Promise<TokenResponse> {
  try {
    return await postJson<TokenResponse>("/change-password", change, bearer(accessToken));
  } catch (caught) {
    const status = caught instanceof ApiError ? caught.status : 0;
    if (status >= 400 && status < 500) {
      throw caught;
    }
    throw new ApiError(
      status,
      UNCONFIRMED_CHANGE_MESSAGE,
      null,
      null,
      "password_change_unconfirmed",
    );
  }
}

export function getCurrentUser(accessToken: string): Promise<UserResponse> {
  return request<UserResponse>("/me", { method: "GET", headers: bearer(accessToken) });
}
