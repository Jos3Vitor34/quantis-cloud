import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { auditExportFilename, downloadAuditExport } from "../src/services/auditApi";
import { ApiError } from "../src/services/authApi";
import { API_BASE_URL } from "../src/types/auth";

const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
const JOB_ID = "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b";
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

function workbookResponse(headers: Record<string, string> = {}): Response {
  return new Response(new Uint8Array([0x50, 0x4b, 0x03, 0x04]), {
    status: 200,
    headers: { "Content-Type": XLSX, ...headers },
  });
}

const SIGNED_URL =
  "https://storage.googleapis.com/quantis-uploads/0b9f8a5e.export.xlsx" +
  "?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Expires=900&X-Goog-Signature=0f1e2d";

function signedUrlResponse(
  override: Record<string, unknown> = {},
  headers: Record<string, string> = { "Content-Type": "application/json" },
): Response {
  const body = {
    download_url: SIGNED_URL,
    expires_at: "2026-12-07T12:15:00Z",
    filename: "Q3_2026_Ledger_audit_report.xlsx",
    ...override,
  };
  return new Response(JSON.stringify(body), { status: 200, headers });
}

describe("highlighted Excel export download", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const createObjectURL = vi.fn<(blob: Blob) => string>(() => "blob:quantis/export");
  const revokeObjectURL = vi.fn<(url: string) => void>();
  let clicked: HTMLAnchorElement[];

  beforeEach(() => {
    fetchMock.mockReset();
    createObjectURL.mockClear();
    revokeObjectURL.mockClear();
    clicked = [];
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL, revokeObjectURL }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push(this);
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("fetches the export with the access token and saves it under the server's filename", async () => {
    fetchMock.mockResolvedValue(
      workbookResponse({
        "Content-Disposition": 'attachment; filename="Q3_2026_Ledger_audit_report.xlsx"',
      }),
    );

    await downloadAuditExport("token-1", JOB_ID, "fallback_audit_report.xlsx");

    const [input, init] = fetchMock.mock.calls[0] ?? [];
    expect(input).toBe(`${AUDITS_URL}/${JOB_ID}/export`);
    expect(init?.method ?? "GET").toBe("GET");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer token-1");
    const [blob] = createObjectURL.mock.calls[0] ?? [];
    expect(blob?.size).toBe(4);
    expect(clicked).toHaveLength(1);
    expect(clicked[0]?.download).toBe("Q3_2026_Ledger_audit_report.xlsx");
    expect(clicked[0]?.href).toBe("blob:quantis/export");
    expect(clicked[0]?.isConnected).toBe(false);
  });

  it("uses the fallback filename when the streamed workbook names none", async () => {
    fetchMock.mockResolvedValue(workbookResponse());

    await downloadAuditExport("token-1", JOB_ID, "ledger_audit_report.xlsx");

    expect(clicked[0]?.download).toBe("ledger_audit_report.xlsx");
  });

  it("downloads a signed storage URL directly, without a second fetch", async () => {
    fetchMock.mockResolvedValue(signedUrlResponse());

    await downloadAuditExport("token-1", JOB_ID, "fallback_audit_report.xlsx");

    // One request (the API's); the browser itself fetches the signed URL, with no token.
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(createObjectURL).not.toHaveBeenCalled();
    expect(clicked).toHaveLength(1);
    expect(clicked[0]?.href).toBe(SIGNED_URL);
    expect(clicked[0]?.download).toBe("Q3_2026_Ledger_audit_report.xlsx");
    expect(clicked[0]?.isConnected).toBe(false);
  });

  it("reads a JSON reply whose media type carries a charset", async () => {
    fetchMock.mockResolvedValue(
      signedUrlResponse({}, { "Content-Type": "application/json; charset=utf-8" }),
    );

    await downloadAuditExport("token-1", JOB_ID, "x.xlsx");

    expect(clicked[0]?.href).toBe(SIGNED_URL);
  });

  it("revokes no object URL for a signed storage URL", async () => {
    vi.useFakeTimers();
    fetchMock.mockResolvedValue(signedUrlResponse());

    await downloadAuditExport("token-1", JOB_ID, "x.xlsx");
    await vi.runAllTimersAsync();

    expect(revokeObjectURL).not.toHaveBeenCalled();
  });

  it.each([
    ["a download_url that is not a string", { download_url: 42 }],
    ["an empty filename", { filename: "" }],
    ["a missing filename", { filename: undefined }],
    ["a javascript: URL", { download_url: "javascript:alert(1)" }],
    ["a data: URL", { download_url: "data:text/html,<script>alert(1)</script>" }],
    ["a relative URL", { download_url: "/export.xlsx" }],
  ])("rejects %s and downloads nothing", async (_label, override) => {
    fetchMock.mockResolvedValue(signedUrlResponse(override));

    const error = await downloadAuditExport("token-1", JOB_ID, "x.xlsx").catch(
      (caught: unknown) => caught,
    );

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 200, errorCode: null });
    expect(clicked).toHaveLength(0);
  });

  it("releases the object URL after the download starts", async () => {
    vi.useFakeTimers();
    fetchMock.mockResolvedValue(workbookResponse());

    await downloadAuditExport("token-1", JOB_ID, "ledger_audit_report.xlsx");
    await vi.runAllTimersAsync();

    expect(revokeObjectURL).toHaveBeenCalledWith("blob:quantis/export");
  });

  it("escapes the job id in the path", async () => {
    fetchMock.mockResolvedValue(workbookResponse());

    await downloadAuditExport("token-1", "../me", "x_audit_report.xlsx");

    expect(fetchMock.mock.calls[0]?.[0]).toBe(`${AUDITS_URL}/..%2Fme/export`);
  });

  it("rejects with the API error and downloads nothing when the job is unfinished", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: "Audit job has not completed processing yet.",
          error_code: "AUDIT_JOB_NOT_COMPLETED",
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(downloadAuditExport("token-1", JOB_ID, "x.xlsx")).rejects.toMatchObject({
      status: 409,
      errorCode: "AUDIT_JOB_NOT_COMPLETED",
    });
    expect(clicked).toHaveLength(0);
    expect(createObjectURL).not.toHaveBeenCalled();
  });

  it("rejects with a network ApiError when the server cannot be reached", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    const error = await downloadAuditExport("token-1", JOB_ID, "x.xlsx").catch(
      (caught: unknown) => caught,
    );

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0 });
  });

  it("waits up to two minutes for a large workbook to be built", async () => {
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

    const pending = downloadAuditExport("token-1", JOB_ID, "x.xlsx").catch(
      (error: unknown) => error,
    );
    await vi.advanceTimersByTimeAsync(119_999);
    expect(signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    expect(signal?.aborted).toBe(true);
    await expect(pending).resolves.toBeInstanceOf(ApiError);
  });
});

describe("export filename", () => {
  it.each([
    ["Q3_2026_Accounts_Payable_Ledger.xlsx", "Q3_2026_Accounts_Payable_Ledger_audit_report.xlsx"],
    ["ledger.csv", "ledger_audit_report.xlsx"],
    ["notes", "notes_audit_report.xlsx"],
    [".csv", "spreadsheet_audit_report.xlsx"],
  ])("names the export of %s %s", (filename, expected) => {
    expect(auditExportFilename(filename)).toBe(expected);
  });
});
