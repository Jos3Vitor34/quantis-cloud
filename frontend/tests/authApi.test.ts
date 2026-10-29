import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, createDemoSession, getCurrentUser } from "../src/services/authApi";
import { API_BASE_URL } from "../src/types/auth";
import type { ErrorResponse, TokenResponse, UserResponse } from "../src/types/auth";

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

function json(body: TokenResponse | UserResponse | ErrorResponse, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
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
});
