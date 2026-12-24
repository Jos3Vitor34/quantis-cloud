import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  getAuditJobReport,
  getAuditJobStatus,
  getExecutiveReport,
  listAuditJobs,
} from "../src/services/auditApi";
import { ApiError } from "../src/services/authApi";
import { API_BASE_URL } from "../src/types/auth";

const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
const JOB_ID = "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b";

describe("audit query client", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function lastCall(): { url: string; init: RequestInit | undefined } {
    const call = fetchMock.mock.calls.at(-1);
    if (call === undefined) {
      throw new Error("fetch was not called");
    }
    const [input, init] = call;
    return { url: typeof input === "string" ? input : input instanceof URL ? input.href : input.url, init };
  }

  it("lists audit jobs with the access token", async () => {
    await expect(listAuditJobs("token-1")).resolves.toEqual({ ok: true });

    const { url, init } = lastCall();
    expect(url).toBe(AUDITS_URL);
    expect(init?.method ?? "GET").toBe("GET");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer token-1");
  });

  it("polls one job's status", async () => {
    await getAuditJobStatus("token-1", JOB_ID);

    expect(lastCall().url).toBe(`${AUDITS_URL}/${JOB_ID}`);
  });

  it("escapes the job id in the path", async () => {
    await getAuditJobStatus("token-1", "../me");

    expect(lastCall().url).toBe(`${AUDITS_URL}/..%2Fme`);
  });

  it("requests a report page with only the filters that are set", async () => {
    await getAuditJobReport("token-1", JOB_ID, { limit: 25, offset: 50 });

    expect(lastCall().url).toBe(`${AUDITS_URL}/${JOB_ID}/report?limit=25&offset=50`);
  });

  it("sends the type and severity filters", async () => {
    await getAuditJobReport("token-1", JOB_ID, {
      anomalyType: "FORMULA_INJECTION",
      severity: "CRITICAL",
      limit: 25,
      offset: 0,
    });

    expect(lastCall().url).toBe(
      `${AUDITS_URL}/${JOB_ID}/report?anomaly_type=FORMULA_INJECTION&severity=CRITICAL&limit=25&offset=0`,
    );
    expect(new Headers(lastCall().init?.headers).get("Authorization")).toBe("Bearer token-1");
  });

  it("rejects with the server's 404 error envelope", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ detail: "Audit job not found.", error_code: "AUDIT_JOB_NOT_FOUND" }),
        { status: 404, headers: { "Content-Type": "application/json" } },
      ),
    );

    const failure = getAuditJobStatus("token-1", JOB_ID);

    await expect(failure).rejects.toBeInstanceOf(ApiError);
    await expect(failure).rejects.toMatchObject({
      status: 404,
      errorCode: "AUDIT_JOB_NOT_FOUND",
    });
  });

  describe("getExecutiveReport", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    it("reads the cached or first report without a force flag", async () => {
      await expect(getExecutiveReport("token-1", JOB_ID)).resolves.toEqual({ ok: true });

      const { url, init } = lastCall();
      expect(url).toBe(`${AUDITS_URL}/${JOB_ID}/executive-report`);
      expect(init?.method ?? "GET").toBe("GET");
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer token-1");
    });

    it("sends force=true to regenerate", async () => {
      await getExecutiveReport("token-1", JOB_ID, { force: true });

      expect(lastCall().url).toBe(`${AUDITS_URL}/${JOB_ID}/executive-report?force=true`);
    });

    it("omits the flag when force is false", async () => {
      await getExecutiveReport("token-1", JOB_ID, { force: false });

      expect(lastCall().url).toBe(`${AUDITS_URL}/${JOB_ID}/executive-report`);
    });

    it.each([
      { force: false, search: "?language=pt-BR" },
      { force: true, search: "?force=true&language=pt-BR" },
    ])("asks for a Portuguese report with force $force", async ({ force, search }) => {
      await getExecutiveReport("token-1", JOB_ID, { force, language: "pt-BR" });

      expect(lastCall().url).toBe(`${AUDITS_URL}/${JOB_ID}/executive-report${search}`);
    });

    it("omits English, the server's default", async () => {
      await getExecutiveReport("token-1", JOB_ID, { language: "en" });

      expect(lastCall().url).toBe(`${AUDITS_URL}/${JOB_ID}/executive-report`);
    });

    it("escapes the job id in the path", async () => {
      await getExecutiveReport("token-1", "../me");

      expect(lastCall().url).toBe(`${AUDITS_URL}/..%2Fme/executive-report`);
    });

    it("rejects a refused regeneration with the error code and Retry-After", async () => {
      fetchMock.mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: "Too many executive report generations. Try again later.",
            error_code: "AUDIT_REPORT_RATE_LIMITED",
          }),
          { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "1800" } },
        ),
      );

      const failure = getExecutiveReport("token-1", JOB_ID, { force: true });

      await expect(failure).rejects.toMatchObject({
        status: 429,
        errorCode: "AUDIT_REPORT_RATE_LIMITED",
        retryAfterSeconds: 1800,
      });
    });

    it("rejects an unfinished job with AUDIT_JOB_NOT_COMPLETED", async () => {
      fetchMock.mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: "Audit job has not completed processing yet.",
            error_code: "AUDIT_JOB_NOT_COMPLETED",
          }),
          { status: 409, headers: { "Content-Type": "application/json" } },
        ),
      );

      await expect(getExecutiveReport("token-1", JOB_ID)).rejects.toMatchObject({
        status: 409,
        errorCode: "AUDIT_JOB_NOT_COMPLETED",
      });
    });

    it("waits up to 150 s for a generation, which may retry Vertex AI three times", async () => {
      vi.useFakeTimers();
      let signal: AbortSignal | null | undefined;
      fetchMock.mockImplementation(
        (_url, init) =>
          new Promise<Response>((_resolve, reject) => {
            signal = init?.signal;
            signal?.addEventListener("abort", () => {
              reject(new DOMException("Aborted", "AbortError"));
            });
          }),
      );

      const pending = getExecutiveReport("token-1", JOB_ID).catch((error: unknown) => error);
      await vi.advanceTimersByTimeAsync(149_999);
      expect(signal?.aborted).toBe(false);
      await vi.advanceTimersByTimeAsync(1);

      expect(signal?.aborted).toBe(true);
      await expect(pending).resolves.toBeInstanceOf(ApiError);
    });
  });
});
