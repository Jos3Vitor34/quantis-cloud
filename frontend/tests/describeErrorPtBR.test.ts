import { afterEach, describe, expect, it, vi } from "vitest";

import { ptBR } from "../src/i18n/ptBR";
import { en } from "../src/i18n/en";
import { ApiError, KNOWN_ERROR_CODES, requestResponse } from "../src/services/authApi";
import type { ApiErrorKind } from "../src/services/authApi";
import { describeError } from "../src/services/describeError";
import type { ErrorCode } from "../src/types/auth";

const CODES = Object.keys(KNOWN_ERROR_CODES) as ErrorCode[];

function kindError(kind: ApiErrorKind): ApiError {
  return new ApiError(0, "English text", null, null, kind);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Portuguese error wording", () => {
  it.each(CODES)("words %s in Portuguese", (code) => {
    const text = ptBR.errors.codes[code];
    expect(text).toBeTruthy();
    const error = new ApiError(400, "Server English detail.", code);
    const described = describeError(error, ptBR);
    expect(described).not.toBe("Server English detail.");
    expect(described.length).toBeGreaterThan(0);
  });

  it.each<[ApiErrorKind, RegExp]>([
    ["network", /servidor/i],
    ["timeout", /demorando/i],
    ["unexpected", /algo deu errado/i],
    ["malformed_export", /exportação/i],
    ["session_ended", /sessão/i],
    ["password_change_unconfirmed", /não foi possível confirmar/i],
  ])("words the %s kind in Portuguese", (kind, pattern) => {
    expect(describeError(kindError(kind), ptBR)).toMatch(pattern);
  });

  it("keeps the English kind texts as before", () => {
    expect(describeError(kindError("network"), en)).toBe(
      "Unable to reach the server. Check your connection and try again.",
    );
    expect(describeError(kindError("session_ended"))).toBe(
      "Your session has ended. Sign in again.",
    );
  });

  it("shows the server detail after a generic sentence for a 422", () => {
    const error = new ApiError(422, "body.email: value is not a valid email", "VALIDATION_ERROR");
    const text = describeError(error, ptBR);
    expect(text).toContain("Detalhe:");
    expect(text).toContain("body.email: value is not a valid email");
  });

  it.each<[number, string]>([
    [1, "Tente novamente em 1 segundo."],
    [5, "Tente novamente em 5 segundos."],
    [60, "Tente novamente em cerca de 1 minuto."],
    [120, "Tente novamente em cerca de 2 minutos."],
  ])("words a Retry-After of %i seconds", (seconds, suffix) => {
    const error = new ApiError(429, "Too many attempts. Try again later.", "AUTH_RATE_LIMITED", seconds);
    const text = describeError(error, ptBR);
    expect(text.endsWith(suffix)).toBe(true);
    expect(text).not.toMatch(/mais tarde/);
    expect(text).not.toMatch(/Try again/);
  });

  it("keeps 'try again later' without a Retry-After value", () => {
    const error = new ApiError(429, "Too many attempts. Try again later.", "AUTH_RATE_LIMITED");
    expect(describeError(error, ptBR)).toMatch(/mais tarde\.$/);
  });

  it("shows the generic Portuguese message for a plain Error", () => {
    expect(describeError(new Error("boom"), ptBR)).toBe(ptBR.errors.kinds.unexpected);
  });
});

describe("errors built outside React carry a kind", () => {
  it("marks an unreachable server as network", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new TypeError("failed")));
    await expect(requestResponse("http://x.test", {})).rejects.toMatchObject({ kind: "network" });
  });

  it("marks an unreadable error body as unexpected", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(new Response("not json", { status: 500 })),
    );
    await expect(requestResponse("http://x.test", {})).rejects.toMatchObject({
      kind: "unexpected",
    });
  });

  it("leaves a parsed ErrorResponse without a kind", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Nope.", error_code: "AUDIT_JOB_NOT_FOUND" }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    await expect(requestResponse("http://x.test", {})).rejects.toMatchObject({ kind: null });
  });
});
