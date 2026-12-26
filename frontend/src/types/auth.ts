// Mirrors specs/openapi.yaml (components.schemas). Keep in sync by hand; the backend
// parity test (T048) guards the server side of the contract.

export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export interface UserResponse {
  id: string;
  email: string;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  /** Access token lifetime in seconds (900 for the default 15 minutes). */
  expires_in: number;
  user: UserResponse;
}

export interface UserRegisterRequest {
  email: string;
  password: string;
}

export interface UserLoginRequest {
  email: string;
  password: string;
}

export interface RefreshRequest {
  refresh_token: string;
}

export interface LogoutRequest {
  refresh_token: string;
}

export interface ChangePasswordRequest {
  current_password: string;
  new_password: string;
}

export interface MessageResponse {
  message: string;
}

export type ErrorCode =
  | "AUTH_EMAIL_ALREADY_EXISTS"
  | "AUTH_INVALID_CREDENTIALS"
  | "AUTH_TOKEN_INVALID"
  | "AUTH_TOKEN_EXPIRED"
  | "AUTH_TOKEN_REVOKED"
  | "AUTH_DEMO_SESSION_EXPIRED"
  | "AUTH_DEMO_RATE_LIMITED"
  | "AUTH_RATE_LIMITED"
  | "AUTH_DEMO_FORBIDDEN"
  | "AUDIT_FILE_TOO_LARGE"
  | "AUDIT_FILE_INVALID"
  | "AUDIT_JOB_NOT_FOUND"
  | "AUDIT_JOB_NOT_COMPLETED"
  | "AUDIT_RATE_LIMITED"
  | "AUDIT_REPORT_RATE_LIMITED"
  | "AUDIT_EXPORT_RATE_LIMITED"
  | "BATCH_EVALUATION_NOT_FOUND"
  | "BATCH_EVALUATION_RATE_LIMITED"
  | "STORAGE_UNAVAILABLE"
  | "VALIDATION_ERROR";

export interface ErrorResponse {
  detail: string;
  error_code: ErrorCode;
}
