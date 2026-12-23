import { describe, expect, it } from "vitest";

import { ptBR } from "../src/i18n/ptBR";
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

describe("describeError for feature 003 error codes", () => {
  it("explains that reports and exports need a completed audit", () => {
    const error = new ApiError(
      409,
      "Audit job has not completed processing yet.",
      "AUDIT_JOB_NOT_COMPLETED",
    );

    expect(describeError(error)).toBe(
      "The executive report and Excel export are available once the audit has completed.",
    );
  });

  it("names the executive report limit and the wait", () => {
    const error = new ApiError(
      429,
      "Too many executive reports requested. Try again later.",
      "AUDIT_REPORT_RATE_LIMITED",
      1800,
    );

    expect(describeError(error)).toBe(
      "You have generated too many executive reports. Try again in about 30 minutes.",
    );
  });

  it("names the executive report limit without a Retry-After value", () => {
    const error = new ApiError(
      429,
      "Too many executive reports requested. Try again later.",
      "AUDIT_REPORT_RATE_LIMITED",
    );

    expect(describeError(error)).toBe(
      "You have generated too many executive reports. Try again later.",
    );
  });

  it("names the Excel export limit and the wait", () => {
    const error = new ApiError(
      429,
      "Too many Excel exports. Try again later.",
      "AUDIT_EXPORT_RATE_LIMITED",
      1800,
    );

    expect(describeError(error)).toBe(
      "You have downloaded too many Excel exports. Try again in about 30 minutes.",
    );
    expect(describeError(error, ptBR)).toBe(
      "Você baixou muitas exportações para Excel. Tente novamente em cerca de 30 minutos.",
    );
  });

  it("keeps the server message for other codes", () => {
    const error = new ApiError(404, "Audit job not found.", "AUDIT_JOB_NOT_FOUND");

    expect(describeError(error)).toBe("Audit job not found.");
  });
});

describe("describeError for feature 004 error codes", () => {
  it("says a batch evaluation could not be found", () => {
    const error = new ApiError(
      404,
      "Transaction batch evaluation not found.",
      "BATCH_EVALUATION_NOT_FOUND",
    );

    expect(describeError(error)).toBe("This batch evaluation could not be found.");
  });

  it("names the batch submission limit and the wait", () => {
    const error = new ApiError(
      429,
      "Too many batch evaluations requested. Try again later.",
      "BATCH_EVALUATION_RATE_LIMITED",
      1800,
    );

    expect(describeError(error)).toBe(
      "You have submitted too many transaction batches. Try again in about 30 minutes.",
    );
  });

  it("names the batch submission limit without a Retry-After value", () => {
    const error = new ApiError(
      429,
      "Too many batch evaluations requested. Try again later.",
      "BATCH_EVALUATION_RATE_LIMITED",
    );

    expect(describeError(error)).toBe(
      "You have submitted too many transaction batches. Try again later.",
    );
  });
});

describe("describeError for feature 008 error codes", () => {
  it("tells a demo visitor how to get what the demo refuses", () => {
    const error = new ApiError(403, "Demo accounts cannot change passwords.", "AUTH_DEMO_FORBIDDEN");

    expect(describeError(error)).toBe(
      "This isn’t available in a demo session. Create an account to use it.",
    );
    expect(describeError(error, ptBR)).toBe(
      "Isso não está disponível em uma sessão de demonstração. Crie uma conta para usar.",
    );
  });
});
