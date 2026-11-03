import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import type { AuditJobResponse } from "../src/types/audit";
import { API_BASE_URL } from "../src/types/auth";
import type { ErrorResponse, TokenResponse } from "../src/types/auth";

const DEMO_URL = `${API_BASE_URL}/api/v1/auth/demo`;
const LOGIN_URL = `${API_BASE_URL}/api/v1/auth/login`;
const REFRESH_URL = `${API_BASE_URL}/api/v1/auth/refresh`;
const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
const DEMO_CAP_BYTES = 5_242_880;

type FetchMock = ReturnType<typeof vi.fn<typeof fetch>>;
type Handler = (init: RequestInit | undefined) => Response | Promise<Response>;

function session(isDemo: boolean, accessToken = "access-token"): TokenResponse {
  const timestamp = new Date().toISOString();
  return {
    access_token: accessToken,
    refresh_token: "refresh-token",
    token_type: "bearer",
    expires_in: 900,
    user: {
      id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
      email: isDemo ? "demo-5f0c1d6e@demo.quantis.local" : "analyst@quantis.io",
      is_demo: isDemo,
      created_at: timestamp,
      updated_at: timestamp,
    },
  };
}

function auditJob(filename = "ledger.csv"): AuditJobResponse {
  const timestamp = new Date().toISOString();
  return {
    id: "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b",
    user_id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
    is_sample: false,
    filename,
    file_format: "CSV",
    file_size_bytes: 64,
    status: "PENDING",
    row_count: null,
    column_count: null,
    anomaly_count: 0,
    error_message: null,
    created_at: timestamp,
    updated_at: timestamp,
    completed_at: null,
  };
}

function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

function errorResponse(
  status: number,
  detail: string,
  errorCode: ErrorResponse["error_code"],
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify({ detail, error_code: errorCode }), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

/** Answers each request by URL; anything unexpected fails the test instead of hanging. */
function routeFetch(fetchMock: FetchMock, routes: Record<string, Handler>): void {
  fetchMock.mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const handler = routes[url];
    if (handler === undefined) {
      return Promise.reject(new Error(`unexpected request to ${url}`));
    }
    return Promise.resolve(handler(init));
  });
}

function uploadCalls(fetchMock: FetchMock): Parameters<typeof fetch>[] {
  return fetchMock.mock.calls.filter(([target]) => target === AUDITS_URL);
}

function sentForm(call: Parameters<typeof fetch> | undefined): FormData {
  const body = call?.[1]?.body;
  if (!(body instanceof FormData)) {
    throw new Error("expected a FormData body");
  }
  return body;
}

function csvFile(name = "ledger.csv", size?: number): File {
  const content =
    size === undefined ? "invoice_id,amount\nINV-001,125.50\n" : new Uint8Array(size).fill(65);
  return new File([content], name, { type: "text/csv" });
}

async function openDemoWorkspace(): Promise<void> {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(screen.getByRole("button", { name: /1-click recruiter demo/i }));
  await screen.findByRole("heading", { name: /sample audit workspace/i });
}

async function openStandardWorkspace(): Promise<void> {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  await userEvent.type(screen.getByLabelText(/^email$/i), "analyst@quantis.io");
  await userEvent.type(screen.getByLabelText(/^password$/i), "Passw0rd1");
  await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
  await screen.findByRole("heading", { name: /your workspace/i });
}

function fileInput(): HTMLElement {
  return screen.getByLabelText(/choose a file/i);
}

function dropZone(): HTMLElement {
  return screen.getByRole("group", { name: /spreadsheet file/i });
}

/** Queries scoped to the upload form (the demo banner is a status region too). */
function uploadForm() {
  return within(screen.getByRole("form", { name: /audit a spreadsheet/i }));
}

function startAudit(): Promise<void> {
  return userEvent.click(screen.getByRole("button", { name: /start audit/i }));
}

describe("spreadsheet upload in the workspace", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("tells demo users their uploads are capped at 5 MB", async () => {
    routeFetch(fetchMock, { [DEMO_URL]: () => jsonResponse(session(true)) });
    await openDemoWorkspace();

    expect(screen.getByText("Up to 5 MB in Demo mode")).toBeVisible();
  });

  it("tells standard users their uploads are capped at 25 MB", async () => {
    routeFetch(fetchMock, { [LOGIN_URL]: () => jsonResponse(session(false)) });
    await openStandardWorkspace();

    expect(screen.getByText("Up to 25 MB")).toBeVisible();
  });

  it("uploads the file and key columns as multipart form data with the access token", async () => {
    let finishUpload: (response: Response) => void = () => undefined;
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () =>
        new Promise<Response>((resolve) => {
          finishUpload = resolve;
        }),
    });
    await openDemoWorkspace();
    const file = csvFile();

    await userEvent.upload(fileInput(), file);
    await userEvent.type(screen.getByLabelText(/key columns/i), " invoice_id, vendor_code ");
    await startAudit();

    expect(screen.getByRole("button", { name: /uploading/i })).toHaveAttribute(
      "aria-busy",
      "true",
    );
    const [call] = uploadCalls(fetchMock);
    expect(call?.[1]?.method).toBe("POST");
    expect(new Headers(call?.[1]?.headers).get("Authorization")).toBe("Bearer access-token");
    // The browser must set the multipart boundary itself.
    expect(new Headers(call?.[1]?.headers).get("Content-Type")).toBeNull();
    const form = sentForm(call);
    expect(form.get("file")).toBe(file);
    expect(form.get("key_columns")).toBe("invoice_id, vendor_code");

    finishUpload(jsonResponse(auditJob(), { status: 202 }));

    expect(await uploadForm().findByRole("status")).toHaveTextContent(
      /ledger\.csv was uploaded\. The audit is pending\./i,
    );
    expect(screen.getByRole("button", { name: /start audit/i })).toHaveAttribute(
      "aria-busy",
      "false",
    );
  });

  it("leaves key_columns out when the field is blank", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () => jsonResponse(auditJob(), { status: 202 }),
    });
    await openDemoWorkspace();

    await userEvent.upload(fileInput(), csvFile());
    await userEvent.type(screen.getByLabelText(/key columns/i), "   ");
    await startAudit();

    await uploadForm().findByRole("status");
    expect(sentForm(uploadCalls(fetchMock)[0]).has("key_columns")).toBe(false);
  });

  it("shows the server's 413 file-too-large message", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () =>
        errorResponse(
          413,
          "The file exceeds the maximum upload size of 5 MB.",
          "AUDIT_FILE_TOO_LARGE",
        ),
    });
    await openDemoWorkspace();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    expect(await uploadForm().findByRole("alert")).toHaveTextContent(
      "The file exceeds the maximum upload size of 5 MB.",
    );
  });

  it("shows the server's 422 invalid-file message", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () =>
        errorResponse(422, "The file content is not CSV text.", "AUDIT_FILE_INVALID"),
    });
    await openDemoWorkspace();

    await userEvent.upload(fileInput(), csvFile("spoofed.csv"));
    await startAudit();

    expect(await uploadForm().findByRole("alert")).toHaveTextContent("The file content is not CSV text.");
  });

  it("shows how long to wait when uploads are rate limited", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () =>
        errorResponse(
          429,
          "Too many spreadsheet uploads. Try again later.",
          "AUDIT_RATE_LIMITED",
          { "Retry-After": "120" },
        ),
    });
    await openDemoWorkspace();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    expect(await uploadForm().findByRole("alert")).toHaveTextContent(
      "Too many spreadsheet uploads. Try again in about 2 minutes.",
    );
  });

  it("accepts a file dropped on the drop zone", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () => jsonResponse(auditJob("dropped.csv"), { status: 202 }),
    });
    await openDemoWorkspace();
    const file = csvFile("dropped.csv");

    fireEvent.dragOver(dropZone(), { dataTransfer: { files: [file] } });
    fireEvent.drop(dropZone(), { dataTransfer: { files: [file] } });

    expect(dropZone()).toHaveTextContent("dropped.csv");
    await startAudit();
    await uploadForm().findByRole("status");
    expect(sentForm(uploadCalls(fetchMock)[0]).get("file")).toBe(file);
  });

  it("asks for a file before uploading", async () => {
    routeFetch(fetchMock, { [DEMO_URL]: () => jsonResponse(session(true)) });
    await openDemoWorkspace();

    await startAudit();

    expect(uploadForm().getByRole("alert")).toHaveTextContent("Choose a .csv or .xlsx file to audit.");
    expect(uploadCalls(fetchMock)).toHaveLength(0);
  });

  it("rejects other file types without uploading them", async () => {
    routeFetch(fetchMock, { [DEMO_URL]: () => jsonResponse(session(true)) });
    await openDemoWorkspace();

    fireEvent.drop(dropZone(), {
      dataTransfer: { files: [new File(["%PDF-1.7"], "report.pdf", { type: "application/pdf" })] },
    });
    await startAudit();

    expect(uploadForm().getByRole("alert")).toHaveTextContent(
      "report.pdf is not a .csv or .xlsx file.",
    );
    expect(uploadCalls(fetchMock)).toHaveLength(0);
  });

  it("rejects files over the tier cap without uploading them", async () => {
    routeFetch(fetchMock, { [DEMO_URL]: () => jsonResponse(session(true)) });
    await openDemoWorkspace();

    await userEvent.upload(fileInput(), csvFile("big.csv", DEMO_CAP_BYTES + 1));
    await startAudit();

    expect(uploadForm().getByRole("alert")).toHaveTextContent(
      "big.csv is larger than the 5 MB upload limit.",
    );
    expect(uploadCalls(fetchMock)).toHaveLength(0);
  });

  it("renews an expired access token once and retries the upload", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(session(false)),
      [REFRESH_URL]: () => jsonResponse(session(false, "renewed-token")),
      [AUDITS_URL]: (init) =>
        new Headers(init?.headers).get("Authorization") === "Bearer renewed-token"
          ? jsonResponse(auditJob(), { status: 202 })
          : errorResponse(401, "Access token has expired.", "AUTH_TOKEN_EXPIRED"),
    });
    await openStandardWorkspace();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    expect(await uploadForm().findByRole("status")).toHaveTextContent(/ledger\.csv was uploaded/i);
    expect(uploadCalls(fetchMock)).toHaveLength(2);
  });
});
