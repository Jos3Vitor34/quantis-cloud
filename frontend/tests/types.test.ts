import { afterEach, describe, expect, expectTypeOf, it, vi } from "vitest";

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
} from "../src/types/auth";

describe("auth types mirror specs/openapi.yaml", () => {
  it("UserResponse is the read-only profile and never carries a password hash", () => {
    expectTypeOf<UserResponse>().toEqualTypeOf<{
      id: string;
      email: string;
      is_demo: boolean;
      created_at: string;
      updated_at: string;
    }>();
    expectTypeOf<UserResponse>().not.toHaveProperty("hashed_password");
  });

  it("TokenResponse embeds the user and is bearer-only", () => {
    expectTypeOf<TokenResponse>().toEqualTypeOf<{
      access_token: string;
      refresh_token: string;
      token_type: "bearer";
      expires_in: number;
      user: UserResponse;
    }>();
  });

  it("request bodies match the registered schemas", () => {
    expectTypeOf<UserRegisterRequest>().toEqualTypeOf<{ email: string; password: string }>();
    expectTypeOf<UserLoginRequest>().toEqualTypeOf<{ email: string; password: string }>();
    expectTypeOf<RefreshRequest>().toEqualTypeOf<{ refresh_token: string }>();
    expectTypeOf<LogoutRequest>().toEqualTypeOf<{ refresh_token: string }>();
    expectTypeOf<ChangePasswordRequest>().toEqualTypeOf<{
      current_password: string;
      new_password: string;
    }>();
  });

  it("MessageResponse is a single human-readable message", () => {
    expectTypeOf<MessageResponse>().toEqualTypeOf<{ message: string }>();
  });

  it("ErrorResponse carries a closed set of machine-readable codes", () => {
    expectTypeOf<ErrorCode>().toEqualTypeOf<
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
      | "VALIDATION_ERROR"
    >();
    expectTypeOf<ErrorResponse>().toEqualTypeOf<{ detail: string; error_code: ErrorCode }>();
  });
});

describe("API_BASE_URL", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it("falls back to the local API when VITE_API_BASE_URL is unset", async () => {
    vi.stubEnv("VITE_API_BASE_URL", undefined);
    vi.resetModules();

    const { API_BASE_URL } = await import("../src/types/auth");

    expect(API_BASE_URL).toBe("http://localhost:8000");
  });

  it("uses VITE_API_BASE_URL when provided", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "https://api.quantis.example");
    vi.resetModules();

    const { API_BASE_URL } = await import("../src/types/auth");

    expect(API_BASE_URL).toBe("https://api.quantis.example");
  });
});
