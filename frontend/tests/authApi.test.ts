import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  changePassword,
  createDemoSession,
  getCurrentUser,
  loginUser,
  logoutAllSessions,
  logoutSession,
  refreshSession,
  registerUser,
} from "../src/services/authApi";
import { API_BASE_URL } from "../src/types/auth";
import type {
  ErrorResponse,
  MessageResponse,
  TokenResponse,
  UserResponse,
} from "../src/types/auth";

const user: UserResponse = {
  id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
  email: "demo-5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11@demo.quantis.local",
  is_demo: true,
  created_at: "2026-10-29T12:00:00Z",
  updated_at: "2026-10-29T12:00:00Z",
};

const tokenResponse: TokenResponse = {
  access_token: "access",
  refresh_token: "refresh",
  token_type: "bearer",
  expires_in: 900,
  user,
};

function json(
  body: TokenResponse | UserResponse | ErrorResponse | MessageResponse,
  init: ResponseInit = {},
): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

/** The JSON body of a recorded fetch call; fails if the body is not a JSON string. */
function sentJson(init: RequestInit | undefined): unknown {
  const body = init?.body;
  if (typeof body !== "string") {
    throw new Error("expected a JSON string body");
  }
  return JSON.parse(body);
}

async function rejectionOf(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ApiError) {
      return error;
    }
    throw error;
  }
  throw new Error("expected the promise to reject with ApiError");
}

describe("authApi", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  describe("createDemoSession", () => {
    it("POSTs to /api/v1/auth/demo without credentials or a body", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await createDemoSession();

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/demo`);
      expect(init?.method).toBe("POST");
      expect(init?.body).toBeUndefined();
      expect(new Headers(init?.headers).has("Authorization")).toBe(false);
    });

    it("returns the parsed TokenResponse", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await expect(createDemoSession()).resolves.toEqual(tokenResponse);
    });

    it("surfaces the ErrorResponse and Retry-After of a 429", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "Too many demo sessions requested. Try again later.", error_code: "AUTH_DEMO_RATE_LIMITED" },
          { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "1800" } },
        ),
      );

      const error = await rejectionOf(createDemoSession());

      expect(error.status).toBe(429);
      expect(error.errorCode).toBe("AUTH_DEMO_RATE_LIMITED");
      expect(error.message).toBe("Too many demo sessions requested. Try again later.");
      expect(error.retryAfterSeconds).toBe(1800);
    });

    it.each([
      "AUDIT_FILE_TOO_LARGE",
      "AUDIT_FILE_INVALID",
      "AUDIT_JOB_NOT_FOUND",
      "AUDIT_RATE_LIMITED",
      "AUDIT_JOB_NOT_COMPLETED",
      "AUDIT_REPORT_RATE_LIMITED",
      "AUDIT_EXPORT_RATE_LIMITED",
      "BATCH_EVALUATION_NOT_FOUND",
      "BATCH_EVALUATION_RATE_LIMITED",
      "STORAGE_UNAVAILABLE",
    ] as const)("keeps the audit error code %s from the shared ErrorResponse", async (code) => {
      fetchMock.mockResolvedValue(
        json({ detail: "Audit request rejected.", error_code: code }, { status: 422 }),
      );

      const error = await rejectionOf(createDemoSession());

      expect(error.errorCode).toBe(code);
      expect(error.message).toBe("Audit request rejected.");
    });

    it("falls back to a generic error when the body is not an ErrorResponse", async () => {
      fetchMock.mockResolvedValue(new Response("<html>Bad Gateway</html>", { status: 502 }));

      const error = await rejectionOf(createDemoSession());

      expect(error.status).toBe(502);
      expect(error.errorCode).toBeNull();
      expect(error.retryAfterSeconds).toBeNull();
      expect(error.message).not.toContain("<html>");
    });

    it("wraps network failures as status 0", async () => {
      fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

      const error = await rejectionOf(createDemoSession());

      expect(error.status).toBe(0);
      expect(error.errorCode).toBeNull();
      expect(error.message).toMatch(/unable to reach/i);
    });
  });

  describe("request timeout", () => {
    function fetchThatNeverAnswers(): AbortSignal[] {
      const signals: AbortSignal[] = [];
      fetchMock.mockImplementation(
        (_url, init) =>
          new Promise<Response>((_resolve, reject) => {
            const signal = init?.signal;
            if (signal) {
              signals.push(signal);
              signal.addEventListener("abort", () => {
                reject(new Error("aborted"));
              });
            }
          }),
      );
      return signals;
    }

    it("aborts a request that gets no answer for 15 seconds and says the server is slow", async () => {
      vi.useFakeTimers();
      const signals = fetchThatNeverAnswers();

      const pending = rejectionOf(createDemoSession());
      await vi.advanceTimersByTimeAsync(14_999);
      expect(signals[0]?.aborted).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      const error = await pending;

      expect(signals[0]?.aborted).toBe(true);
      expect(error.status).toBe(0);
      expect(error.errorCode).toBeNull();
      expect(error.message).toMatch(/taking too long/i);
    });

    it("does not abort a request that answered in time", async () => {
      vi.useFakeTimers();
      let signal: AbortSignal | null | undefined;
      fetchMock.mockImplementation((_url, init) => {
        signal = init?.signal;
        return Promise.resolve(json(tokenResponse));
      });

      await createDemoSession();
      await vi.advanceTimersByTimeAsync(60_000);

      expect(signal).toBeDefined();
      expect(signal?.aborted).toBe(false);
    });
  });

  describe("getCurrentUser", () => {
    it("GETs /api/v1/auth/me with the bearer token and returns the profile", async () => {
      fetchMock.mockResolvedValue(json(user));

      await expect(getCurrentUser("access-token")).resolves.toEqual(user);

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/me`);
      expect(init?.method ?? "GET").toBe("GET");
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer access-token");
    });

    it("surfaces an expired demo session", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "Demo session has expired.", error_code: "AUTH_DEMO_SESSION_EXPIRED" },
          { status: 401 },
        ),
      );

      const error = await rejectionOf(getCurrentUser("access-token"));

      expect(error.status).toBe(401);
      expect(error.errorCode).toBe("AUTH_DEMO_SESSION_EXPIRED");
    });
  });

  describe("registerUser", () => {
    const registered: UserResponse = { ...user, email: "analyst@quantis.io", is_demo: false };
    const credentials = { email: "analyst@quantis.io", password: "Passw0rd1" };

    it("POSTs the credentials as JSON to /api/v1/auth/register without authorization", async () => {
      fetchMock.mockResolvedValue(json(registered, { status: 201 }));

      await registerUser(credentials);

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/register`);
      expect(init?.method).toBe("POST");
      const headers = new Headers(init?.headers);
      expect(headers.get("Content-Type")).toBe("application/json");
      expect(headers.has("Authorization")).toBe(false);
      expect(sentJson(init)).toEqual(credentials);
    });

    it("returns the created user profile", async () => {
      fetchMock.mockResolvedValue(json(registered, { status: 201 }));

      await expect(registerUser(credentials)).resolves.toEqual(registered);
    });

    it("surfaces a duplicate e-mail as a 409 with its error code", async () => {
      fetchMock.mockResolvedValue(
        json(
          {
            detail: "An account with this email already exists.",
            error_code: "AUTH_EMAIL_ALREADY_EXISTS",
          },
          { status: 409 },
        ),
      );

      const error = await rejectionOf(registerUser(credentials));

      expect(error.status).toBe(409);
      expect(error.errorCode).toBe("AUTH_EMAIL_ALREADY_EXISTS");
    });

    it("surfaces a 422 with the server's field details", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "body.password: String should have at least 8 characters", error_code: "VALIDATION_ERROR" },
          { status: 422 },
        ),
      );

      const error = await rejectionOf(registerUser(credentials));

      expect(error.status).toBe(422);
      expect(error.errorCode).toBe("VALIDATION_ERROR");
      expect(error.message).toContain("body.password");
    });
  });

  describe("loginUser", () => {
    const credentials = { email: "analyst@quantis.io", password: "Passw0rd1" };

    it("POSTs the credentials as JSON to /api/v1/auth/login without authorization", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await loginUser(credentials);

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/login`);
      expect(init?.method).toBe("POST");
      const headers = new Headers(init?.headers);
      expect(headers.get("Content-Type")).toBe("application/json");
      expect(headers.has("Authorization")).toBe(false);
      expect(sentJson(init)).toEqual(credentials);
    });

    it("returns the parsed TokenResponse", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await expect(loginUser(credentials)).resolves.toEqual(tokenResponse);
    });

    it("surfaces invalid credentials as a 401 with its error code", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "Invalid email or password.", error_code: "AUTH_INVALID_CREDENTIALS" },
          { status: 401 },
        ),
      );

      const error = await rejectionOf(loginUser(credentials));

      expect(error.status).toBe(401);
      expect(error.errorCode).toBe("AUTH_INVALID_CREDENTIALS");
      expect(error.message).toBe("Invalid email or password.");
    });
  });

  describe("refreshSession", () => {
    it("POSTs the refresh token as JSON to /api/v1/auth/refresh without authorization", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await refreshSession("old-refresh-token");

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/refresh`);
      expect(init?.method).toBe("POST");
      const headers = new Headers(init?.headers);
      expect(headers.get("Content-Type")).toBe("application/json");
      expect(headers.has("Authorization")).toBe(false);
      expect(sentJson(init)).toEqual({ refresh_token: "old-refresh-token" });
    });

    it("returns the rotated TokenResponse", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await expect(refreshSession("old-refresh-token")).resolves.toEqual(tokenResponse);
    });

    it("surfaces a replayed token as a 401 with its error code", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "Refresh token has been revoked.", error_code: "AUTH_TOKEN_REVOKED" },
          { status: 401 },
        ),
      );

      const error = await rejectionOf(refreshSession("old-refresh-token"));

      expect(error.status).toBe(401);
      expect(error.errorCode).toBe("AUTH_TOKEN_REVOKED");
    });
  });

  describe("logoutSession", () => {
    it("POSTs the refresh token as JSON to /api/v1/auth/logout without authorization", async () => {
      fetchMock.mockResolvedValue(json({ message: "Session terminated successfully." }));

      await logoutSession("live-refresh-token");

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/logout`);
      expect(init?.method).toBe("POST");
      expect(new Headers(init?.headers).has("Authorization")).toBe(false);
      expect(sentJson(init)).toEqual({ refresh_token: "live-refresh-token" });
    });

    it("returns the confirmation message", async () => {
      fetchMock.mockResolvedValue(json({ message: "Session terminated successfully." }));

      await expect(logoutSession("live-refresh-token")).resolves.toEqual({
        message: "Session terminated successfully.",
      });
    });

    it("surfaces an unrecognized token as a 401", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "Refresh token is invalid.", error_code: "AUTH_TOKEN_INVALID" },
          { status: 401 },
        ),
      );

      const error = await rejectionOf(logoutSession("unknown-refresh-token"));

      expect(error.status).toBe(401);
      expect(error.errorCode).toBe("AUTH_TOKEN_INVALID");
    });
  });

  describe("logoutAllSessions", () => {
    it("POSTs to /api/v1/auth/logout-all with the bearer token and no body", async () => {
      const answer = { message: "All sessions terminated successfully." };
      fetchMock.mockResolvedValue(json(answer));

      await expect(logoutAllSessions("access")).resolves.toEqual(answer);

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/logout-all`);
      expect(init?.method).toBe("POST");
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer access");
      expect(init?.body).toBeUndefined();
    });
  });

  describe("changePassword", () => {
    const change = { current_password: "Passw0rd1", new_password: "N3wPassword" };

    it("POSTs both passwords as JSON with the bearer token and returns the new tokens", async () => {
      fetchMock.mockResolvedValue(json(tokenResponse));

      await expect(changePassword("access", change)).resolves.toEqual(tokenResponse);

      const [url, init] = fetchMock.mock.calls[0] ?? [];
      expect(url).toBe(`${API_BASE_URL}/api/v1/auth/change-password`);
      expect(init?.method).toBe("POST");
      const headers = new Headers(init?.headers);
      expect(headers.get("Content-Type")).toBe("application/json");
      expect(headers.get("Authorization")).toBe("Bearer access");
      expect(sentJson(init)).toEqual(change);
    });

    // The server may have changed the password before its answer was lost, so none of these may
    // read as a plain failure.
    it.each<[string, () => Promise<Response>, number]>([
      ["no answer arrives", () => Promise.reject(new TypeError("Failed to fetch")), 0],
      [
        "the server fails",
        () =>
          Promise.resolve(
            json({ detail: "Boom.", error_code: "VALIDATION_ERROR" }, { status: 500 }),
          ),
        500,
      ],
      [
        "a proxy answers for it",
        () => Promise.resolve(new Response("Bad gateway", { status: 502 })),
        502,
      ],
      ["the answer is cut short", () => Promise.resolve(new Response('{"access_tok')), 0],
    ])("says the change is unconfirmed when %s", async (_name, answer, status) => {
      fetchMock.mockImplementation(answer);

      const error = await rejectionOf(changePassword("access-token", change));

      expect(error.kind).toBe("password_change_unconfirmed");
      expect(error.status).toBe(status);
      expect(error.errorCode).toBeNull();
    });

    it("surfaces a demo account's refusal with its error code", async () => {
      fetchMock.mockResolvedValue(
        json(
          { detail: "Demo accounts cannot change passwords.", error_code: "AUTH_DEMO_FORBIDDEN" },
          { status: 403 },
        ),
      );

      const error = await rejectionOf(changePassword("access", change));

      expect(error.status).toBe(403);
      expect(error.errorCode).toBe("AUTH_DEMO_FORBIDDEN");
    });
  });
});
