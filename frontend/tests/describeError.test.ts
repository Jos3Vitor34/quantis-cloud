import { describe, expect, it } from "vitest";

import { ApiError } from "../src/services/authApi";
import { describeError } from "../src/services/describeError";

function rateLimited(retryAfterSeconds: number | null): ApiError {
  return new ApiError(
    429,
    "Too many attempts. Try again later.",
    "AUTH_RATE_LIMITED",
    retryAfterSeconds,
  );
}

describe("describeError for rate-limited responses", () => {
  it("shows seconds when the wait is under a minute", () => {
    expect(describeError(rateLimited(5))).toBe("Too many attempts. Try again in 5 seconds.");
  });

  it("uses the singular for a one second wait", () => {
    expect(describeError(rateLimited(1))).toBe("Too many attempts. Try again in 1 second.");
  });

  it("still shows seconds at 59", () => {
    expect(describeError(rateLimited(59))).toBe("Too many attempts. Try again in 59 seconds.");
  });

  it("switches to minutes at 60 seconds", () => {
    expect(describeError(rateLimited(60))).toBe(
      "Too many attempts. Try again in about 1 minute.",
    );
  });

  it("rounds longer waits up to whole minutes", () => {
    expect(describeError(rateLimited(61))).toBe(
      "Too many attempts. Try again in about 2 minutes.",
    );
  });

  it("falls back to the server message without a Retry-After value", () => {
    expect(describeError(rateLimited(null))).toBe("Too many attempts. Try again later.");
  });
});
