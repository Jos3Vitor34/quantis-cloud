import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import type { AnomalyResponse, AuditJobResponse } from "../src/types/audit";
import { API_BASE_URL } from "../src/types/auth";
import type { ErrorResponse, TokenResponse } from "../src/types/auth";
import {
  anomaly,
  CONFORMING_AMOUNTS,
  DEVIATING_AMOUNTS,
  executiveReport,
  job as fixtureJob,
  report as fixtureReport,
  summary,
} from "./auditFixtures";

const DEMO_URL = `${API_BASE_URL}/api/v1/auth/demo`;
const LOGIN_URL = `${API_BASE_URL}/api/v1/auth/login`;
const REFRESH_URL = `${API_BASE_URL}/api/v1/auth/refresh`;
const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
const BATCHES_URL = `${API_BASE_URL}/api/v1/batches`;
const DEMO_CAP_BYTES = 5_242_880;

type FetchMock = ReturnType<typeof vi.fn<typeof fetch>>;
type Handler = (init: RequestInit | undefined, url: URL) => Response | Promise<Response>;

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

function requestUrl(input: Parameters<typeof fetch>[0]): string {
  return typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
}

/**
 * Answers each request by "METHOD url" or by bare url (any method), ignoring the query string;
 * anything unexpected fails the request instead of hanging. The workspace lists audits as soon
 * as it opens, so `GET /api/v1/audits` answers with an empty list unless a test overrides it. A
 * completed audit loads its executive report, so any `.../executive-report` path answers with
 * the fixture report unless a test routes it.
 */
function routeFetch(fetchMock: FetchMock, routes: Record<string, Handler>): void {
  const table: Record<string, Handler> = {
    [DEMO_URL]: () => jsonResponse(session(true)),
    [LOGIN_URL]: () => jsonResponse(session(false)),
    [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [], total: 0 }),
    // The batch panel (feature 004) lists batches as the workspace opens.
    [`GET ${BATCHES_URL}`]: () => jsonResponse({ items: [], total: 0 }),
    ...routes,
  };
  fetchMock.mockImplementation((input, init) => {
    const url = new URL(requestUrl(input));
    const path = `${url.origin}${url.pathname}`;
    const method = init?.method ?? "GET";
    const handler =
      table[`${method} ${path}`] ??
      table[path] ??
      (path.endsWith("/executive-report") ? () => jsonResponse(executiveReport()) : undefined);
    if (handler === undefined) {
      return Promise.reject(new Error(`unexpected request to ${method} ${url.href}`));
    }
    return Promise.resolve(handler(init, url));
  });
}

function uploadCalls(fetchMock: FetchMock): Parameters<typeof fetch>[] {
  return fetchMock.mock.calls.filter(
    ([target, init]) => requestUrl(target) === AUDITS_URL && init?.method === "POST",
  );
}

function getCalls(fetchMock: FetchMock, path: string): URL[] {
  return fetchMock.mock.calls
    .filter(([, init]) => (init?.method ?? "GET") === "GET")
    .map(([target]) => new URL(requestUrl(target)))
    .filter((url) => `${url.origin}${url.pathname}` === path);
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
  await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));
  await screen.findByRole("heading", { name: /sample audit workspace/i });
}

async function openStandardWorkspace(): Promise<void> {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
  const dialog = screen.getByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText(/^email$/i), "analyst@quantis.io");
  await userEvent.type(within(dialog).getByLabelText(/^password$/i), "Passw0rd1");
  await userEvent.click(within(dialog).getByRole("button", { name: /^sign in$/i }));
  await screen.findByRole("heading", { name: /your workspace/i });
}

async function openUploadDrawer(): Promise<void> {
  if (screen.queryByRole("form", { name: /audit a spreadsheet/i }) === null) {
    await userEvent.click(screen.getByRole("button", { name: /\+ new audit/i }));
  }
}

async function openBenfordTab(): Promise<void> {
  await userEvent.click(await screen.findByRole("tab", { name: /benford/i }));
}

async function openFindingsTab(): Promise<void> {
  await userEvent.click(await screen.findByRole("tab", { name: /findings & columns/i }));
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
    await openUploadDrawer();

    expect(screen.getByText("Up to 5 MB in Demo mode")).toBeVisible();
  });

  it("tells standard users their uploads are capped at 25 MB", async () => {
    routeFetch(fetchMock, { [LOGIN_URL]: () => jsonResponse(session(false)) });
    await openStandardWorkspace();
    await openUploadDrawer();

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
    await openUploadDrawer();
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

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(await auditList().findByRole("button", { name: /ledger\.csv/ })).toBeVisible();
  });

  it("leaves key_columns out when the field is blank", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () => jsonResponse(auditJob(), { status: 202 }),
    });
    await openDemoWorkspace();
    await openUploadDrawer();

    await userEvent.upload(fileInput(), csvFile());
    await userEvent.type(screen.getByLabelText(/key columns/i), "   ");
    await startAudit();

    await waitFor(() => {
      expect(uploadCalls(fetchMock)).toHaveLength(1);
    });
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
    await openUploadDrawer();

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
    await openUploadDrawer();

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
    await openUploadDrawer();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    expect(await uploadForm().findByRole("alert")).toHaveTextContent(
      "Too many spreadsheet uploads. Try again in about 2 minutes.",
    );
  });

  it("does not blame the visitor's connection when the file storage is down", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () =>
        errorResponse(
          503,
          "File storage is temporarily unavailable. Please try again in a moment.",
          "STORAGE_UNAVAILABLE",
        ),
    });
    await openDemoWorkspace();
    await openUploadDrawer();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    expect(await uploadForm().findByRole("alert")).toHaveTextContent(
      "File storage is temporarily unavailable. Please try again in a moment.",
    );
  });

  it("accepts a file dropped on the drop zone", async () => {
    routeFetch(fetchMock, {
      [DEMO_URL]: () => jsonResponse(session(true)),
      [AUDITS_URL]: () => jsonResponse(auditJob("dropped.csv"), { status: 202 }),
    });
    await openDemoWorkspace();
    await openUploadDrawer();
    const file = csvFile("dropped.csv");

    fireEvent.dragOver(dropZone(), { dataTransfer: { files: [file] } });
    fireEvent.drop(dropZone(), { dataTransfer: { files: [file] } });

    expect(dropZone()).toHaveTextContent("dropped.csv");
    await startAudit();
    await waitFor(() => {
      expect(uploadCalls(fetchMock)).toHaveLength(1);
    });
    expect(sentForm(uploadCalls(fetchMock)[0]).get("file")).toBe(file);
  });

  it("asks for a file before uploading", async () => {
    routeFetch(fetchMock, { [DEMO_URL]: () => jsonResponse(session(true)) });
    await openDemoWorkspace();
    await openUploadDrawer();

    await startAudit();

    expect(uploadForm().getByRole("alert")).toHaveTextContent("Choose a .csv or .xlsx file to audit.");
    expect(uploadCalls(fetchMock)).toHaveLength(0);
  });

  it("rejects other file types without uploading them", async () => {
    routeFetch(fetchMock, { [DEMO_URL]: () => jsonResponse(session(true)) });
    await openDemoWorkspace();
    await openUploadDrawer();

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
    await openUploadDrawer();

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
    await openUploadDrawer();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    await waitFor(() => {
      expect(uploadCalls(fetchMock)).toHaveLength(2);
    });
  });
});

// --- US3 (T039): job list, polling and report ---------------------------------------------------

const POLL_INTERVAL_MS = 1_500;

// Fake time advanced per act() scope (see `advance`).
const ACT_STEP_MS = 250;

/**
 * Run fake timers inside act(), so the state updates they cause are flushed without warnings.
 *
 * React runs effects only when an act() scope ends, and each poll is scheduled by an effect, so a
 * poll scheduled mid-scope starts its timer at the scope's end. Short scopes keep that lag small:
 * one scope per polling interval would let a shorter interval (say 1 s) pass the timing checks.
 */
async function advance(ms: number): Promise<void> {
  let remaining = ms;
  do {
    const step = Math.min(remaining, ACT_STEP_MS);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(step);
    });
    remaining -= step;
  } while (remaining > 0);
}

const TRAVEL = fixtureJob({
  id: "7d1e4c52-3f0a-5b8e-9c2d-1a4b6e8f0c11",
  user_id: null,
  is_sample: true,
  filename: "FY2026_Travel_Expense_Reimbursements.csv",
  row_count: 420,
  column_count: 8,
  anomaly_count: 3,
  created_at: "2026-10-12T09:15:00Z",
});
const PAYABLES = fixtureJob({
  id: "2c9a7b13-8e4d-5f61-a0b2-c3d4e5f60718",
  user_id: null,
  is_sample: true,
  filename: "Q3_2026_Accounts_Payable_Ledger.xlsx",
  file_format: "XLSX",
  row_count: 362,
  column_count: 8,
  anomaly_count: 14,
  created_at: "2026-10-05T14:30:00Z",
});
const FINDINGS = [
  anomaly("FORMULA_INJECTION", "CRITICAL", {
    row_index: 206,
    column_name: "description",
    observed_value: "'=WEBSERVICE(\"http://expense-sync.example\")",
  }),
  anomaly("OUTLIER_IQR", "HIGH", { row_index: 89 }),
  anomaly("MISSING_VALUE", "LOW", { row_index: 41, column_name: "merchant", observed_value: "" }),
];

function runningJob(): AuditJobResponse {
  return fixtureJob({
    status: "PROCESSING",
    row_count: null,
    column_count: null,
    anomaly_count: 0,
    completed_at: null,
  });
}

function jobUrl(id: string): string {
  return `${AUDITS_URL}/${id}`;
}

function reportUrl(id: string): string {
  return `${AUDITS_URL}/${id}/report`;
}

/** Serves `findings` filtered and paged by the request's query, like the API does. */
function reportHandler(
  reportJob: AuditJobResponse,
  findings: AnomalyResponse[],
  benfordAnalysis = CONFORMING_AMOUNTS,
): Handler {
  return (_init, url) => {
    const type = url.searchParams.get("anomaly_type");
    const severity = url.searchParams.get("severity");
    const limit = Number(url.searchParams.get("limit") ?? "100");
    const offset = Number(url.searchParams.get("offset") ?? "0");
    const matching = findings.filter(
      (finding) =>
        (type === null || finding.anomaly_type === type) &&
        (severity === null || finding.severity === severity),
    );
    return jsonResponse(
      fixtureReport(reportJob, matching.slice(offset, offset + limit), {
        metadata_summary: summary({ benford_analyses: [benfordAnalysis] }),
        total_anomalies: matching.length,
        limit,
        offset,
      }),
    );
  };
}

function auditList() {
  return within(screen.getByRole("navigation", { name: "Audits" }));
}

async function findReport(filename: string) {
  return within(await screen.findByRole("region", { name: filename }));
}

function findingRows(): HTMLElement[] {
  return within(screen.getByRole("table", { name: /findings/i }))
    .getAllByRole("row")
    .slice(1);
}

describe("audit reports in the workspace", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("opens the newest sample audit for a demo session", async () => {
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL, PAYABLES], total: 2 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, FINDINGS),
    });

    await openDemoWorkspace();

    const travel = await auditList().findByRole("button", { name: /FY2026_Travel/ });
    const payables = auditList().getByRole("button", { name: /Q3_2026_Accounts_Payable/ });
    expect(travel).toHaveAttribute("aria-current", "true");
    expect(payables).not.toHaveAttribute("aria-current");
    expect(auditList().getAllByText("Sample")).toHaveLength(2);
    const reportView = await findReport(TRAVEL.filename);
    await openBenfordTab();
    expect(
      await reportView.findByRole("figure", { name: /leading digits of amount_usd/i }),
    ).toHaveTextContent("Conforms to Benford's Law");
    await openFindingsTab();
    expect(findingRows()).toHaveLength(3);
    expect(reportView.getByText("420")).toBeVisible();
    const [request] = getCalls(fetchMock, reportUrl(TRAVEL.id));
    expect(request?.search).toBe("?limit=25&offset=0");
  });

  it("opens another audit from the list", async () => {
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL, PAYABLES], total: 2 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, FINDINGS),
      [reportUrl(PAYABLES.id)]: reportHandler(PAYABLES, FINDINGS.slice(0, 1), DEVIATING_AMOUNTS),
    });
    await openDemoWorkspace();
    await findReport(TRAVEL.filename);

    await userEvent.click(auditList().getByRole("button", { name: /Q3_2026_Accounts_Payable/ }));

    const reportView = await findReport(PAYABLES.filename);
    await openBenfordTab();
    expect(
      await reportView.findByText("Deviates from Benford's Law"),
    ).toBeVisible();
    expect(auditList().getByRole("button", { name: /Q3_2026_Accounts_Payable/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });

  it("lays each workspace out as a rail of action and list beside the selected item", async () => {
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL, PAYABLES], total: 2 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, FINDINGS),
    });
    await openDemoWorkspace();

    const audits = within(screen.getByRole("region", { name: "Spreadsheet audits" }));
    const list = audits.getByRole("navigation", { name: "Audits" });
    const newAuditBtn = audits.getByRole("button", { name: /\+ new audit/i });
    const report = await audits.findByRole("region", { name: TRAVEL.filename });
    expect(newAuditBtn).toBeVisible();
    expect(list.parentElement?.contains(report)).toBe(false);
    expect(list.compareDocumentPosition(report)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(within(report).getByText("Complete")).toBeVisible();

    await userEvent.click(screen.getByRole("tab", { name: "Transaction batches" }));
    const batches = within(screen.getByRole("region", { name: "Transaction batches" }));
    expect(batches.getByRole("navigation", { name: /evaluated batches/i })).toBeVisible();
    expect(batches.getByRole("button", { name: /\+ new batch/i })).toBeVisible();
  });

  it("polls a running audit every 1.5 seconds until it completes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running = fixtureJob({
      status: "PROCESSING",
      row_count: null,
      column_count: null,
      anomaly_count: 0,
      completed_at: null,
    });
    const statusReplies = [running, fixtureJob()];
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [running], total: 1 }),
      [jobUrl(running.id)]: () => jsonResponse(statusReplies.shift() ?? fixtureJob()),
      [reportUrl(running.id)]: reportHandler(fixtureJob(), FINDINGS),
    });
    await openStandardWorkspace();

    const reportView = await findReport(running.filename);
    expect(reportView.getByText("The audit is running.")).toBeVisible();
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(0);

    await advance(POLL_INTERVAL_MS);
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(1);
    expect(getCalls(fetchMock, reportUrl(running.id))).toHaveLength(0);

    await advance(POLL_INTERVAL_MS);
    await openFindingsTab();
    expect(await screen.findByRole("table", { name: /findings/i })).toBeVisible();
    expect(auditList().getByRole("button", { name: /ledger\.csv/ })).toHaveTextContent("Complete");

    // Finished: no more polling.
    await advance(POLL_INTERVAL_MS * 3);
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(2);
    expect(getCalls(fetchMock, reportUrl(running.id))).toHaveLength(1);
  });

  it("announces when a polled audit completes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running = runningJob();
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [running], total: 1 }),
      [jobUrl(running.id)]: () => jsonResponse(fixtureJob()),
      [reportUrl(running.id)]: reportHandler(fixtureJob(), FINDINGS),
    });
    await openStandardWorkspace();
    const reportView = await findReport(running.filename);
    const live = reportView.getByRole("status", { name: "Audit status" });

    await advance(POLL_INTERVAL_MS);

    await waitFor(() => {
      expect(live).toHaveTextContent("The audit is complete. 3 findings.");
    });
    // The same live region, so screen readers hear the change.
    expect(reportView.getByRole("status", { name: "Audit status" })).toBe(live);
  });

  it("keeps polling after a failed status check, backing off", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running = runningJob();
    const replies: (() => Response)[] = [
      () => new Response("Bad Gateway", { status: 502 }),
      () => jsonResponse(fixtureJob()),
    ];
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [running], total: 1 }),
      [jobUrl(running.id)]: () => (replies.shift() ?? (() => jsonResponse(fixtureJob())))(),
      [reportUrl(running.id)]: reportHandler(fixtureJob(), FINDINGS),
    });
    await openStandardWorkspace();
    const reportView = await findReport(running.filename);

    await advance(POLL_INTERVAL_MS);
    expect(await reportView.findByRole("alert")).toHaveTextContent(
      /^The audit status could not be refreshed\./,
    );

    // The retry waits twice as long.
    await advance(POLL_INTERVAL_MS);
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(1);
    await advance(POLL_INTERVAL_MS);

    await openFindingsTab();
    expect(await screen.findByRole("table", { name: /findings/i })).toBeVisible();
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(2);
    expect(reportView.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("pauses polling while the tab is hidden", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let visibility: DocumentVisibilityState = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
    const running = runningJob();
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [running], total: 1 }),
      [jobUrl(running.id)]: () => jsonResponse(running),
    });
    await openStandardWorkspace();
    await findReport(running.filename);

    visibility = "hidden";
    document.dispatchEvent(new Event("visibilitychange"));
    await advance(POLL_INTERVAL_MS * 4);
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(0);

    visibility = "visible";
    document.dispatchEvent(new Event("visibilitychange"));
    await advance(POLL_INTERVAL_MS);
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(1);
  });

  it("stops polling after five minutes and offers to check again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running = runningJob();
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [running], total: 1 }),
      [jobUrl(running.id)]: () => jsonResponse(running),
    });
    await openStandardWorkspace();
    const reportView = await findReport(running.filename);

    await advance(5 * 60_000 + POLL_INTERVAL_MS);
    const polls = getCalls(fetchMock, jobUrl(running.id)).length;
    await advance(POLL_INTERVAL_MS * 10);

    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(polls);
    expect(polls).toBeGreaterThan(100);
    expect(reportView.getByText(/taking longer than expected/i)).toBeVisible();

    await userEvent.click(reportView.getByRole("button", { name: "Check again" }));
    // The click checks at once, without waiting for the polling interval.
    await advance(0);

    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(polls + 1);
    expect(reportView.queryByRole("button", { name: "Check again" })).not.toBeInTheDocument();

    // Then polling resumes at the normal interval.
    await advance(POLL_INTERVAL_MS);
    expect(getCalls(fetchMock, jobUrl(running.id))).toHaveLength(polls + 2);
  });

  it("selects and polls a job right after it is uploaded", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const pending = fixtureJob({
      status: "PENDING",
      row_count: null,
      column_count: null,
      anomaly_count: 0,
      completed_at: null,
      created_at: new Date().toISOString(),
    });
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL], total: 1 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, FINDINGS),
      [`POST ${AUDITS_URL}`]: () => jsonResponse(pending, { status: 202 }),
      [jobUrl(pending.id)]: () => jsonResponse(fixtureJob()),
      [reportUrl(pending.id)]: reportHandler(fixtureJob(), FINDINGS.slice(1)),
    });
    await openDemoWorkspace();
    await findReport(TRAVEL.filename);
    await openUploadDrawer();

    await userEvent.upload(fileInput(), csvFile());
    await startAudit();

    const uploaded = await auditList().findByRole("button", { name: /ledger\.csv/ });
    expect(uploaded).toHaveAttribute("aria-current", "true");
    expect(auditList().getAllByRole("button")[0]).toBe(uploaded);
    expect((await findReport("ledger.csv")).getByText("The audit is pending.")).toBeVisible();

    await advance(POLL_INTERVAL_MS);
    await openFindingsTab();
    await screen.findByRole("table", { name: /findings/i });
    expect(findingRows()).toHaveLength(2);
  });

  it("explains why an audit failed", async () => {
    const failed = fixtureJob({
      status: "FAILED",
      row_count: null,
      column_count: null,
      anomaly_count: 0,
      error_message: "The spreadsheet has no data rows.",
    });
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [failed], total: 1 }),
    });
    await openStandardWorkspace();

    const reportView = await findReport(failed.filename);
    expect(reportView.getByText("The spreadsheet has no data rows.")).toBeVisible();
    expect(getCalls(fetchMock, reportUrl(failed.id))).toHaveLength(0);
  });

  it("filters findings by type and severity", async () => {
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL], total: 1 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, FINDINGS),
    });
    await openDemoWorkspace();
    await openFindingsTab();
    await screen.findByRole("table", { name: /findings/i });

    await userEvent.selectOptions(screen.getByLabelText("Finding type"), "FORMULA_INJECTION");

    await waitFor(() => {
      expect(findingRows()).toHaveLength(1);
    });
    expect(findingRows()[0]).toHaveTextContent("Formula injection");
    expect(getCalls(fetchMock, reportUrl(TRAVEL.id)).at(-1)?.search).toBe(
      "?anomaly_type=FORMULA_INJECTION&limit=25&offset=0",
    );

    await userEvent.selectOptions(screen.getByLabelText("Severity"), "LOW");

    expect(await screen.findByText("No findings match these filters.")).toBeVisible();
    expect(getCalls(fetchMock, reportUrl(TRAVEL.id)).at(-1)?.search).toBe(
      "?anomaly_type=FORMULA_INJECTION&severity=LOW&limit=25&offset=0",
    );
  });

  it("pages through findings 25 at a time", async () => {
    const many = Array.from({ length: 30 }, (_, index) =>
      anomaly("MISSING_VALUE", "LOW", { row_index: index + 1 }),
    );
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL], total: 1 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, many),
    });
    await openDemoWorkspace();
    await openFindingsTab();
    expect(await screen.findByText("Showing 1–25 of 30 findings")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));

    expect(await screen.findByText("Showing 26–30 of 30 findings")).toBeVisible();
    expect(findingRows()).toHaveLength(5);
    expect(getCalls(fetchMock, reportUrl(TRAVEL.id)).at(-1)?.search).toBe("?limit=25&offset=25");
  });

  it("invites a new user to upload when there are no audits yet", async () => {
    routeFetch(fetchMock, {});
    await openStandardWorkspace();

    expect(await auditList().findByText(/no audits yet/i)).toBeVisible();
  });

  it("says when the audit list cannot be loaded", async () => {
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => new Response("Service Unavailable", { status: 503 }),
    });
    await openStandardWorkspace();

    expect(await auditList().findByRole("alert")).toHaveTextContent(
      /^Your audits could not be loaded\./,
    );
  });
});

// --- Feature 003 US1 + US2 (T024/T025): executive report and Excel export -----------------------

const XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const DOWNLOAD_NAME = /download highlighted excel \(\.xlsx\)/i;

function executiveReportUrl(id: string): string {
  return `${AUDITS_URL}/${id}/executive-report`;
}

function exportUrl(id: string): string {
  return `${AUDITS_URL}/${id}/export`;
}

function workbook(filename: string): Response {
  return new Response(new Uint8Array([0x50, 0x4b, 0x03, 0x04]), {
    status: 200,
    headers: {
      "Content-Type": XLSX_TYPE,
      "Content-Disposition": `attachment; filename="${filename}"`,
    },
  });
}

describe("executive report and Excel export in the workspace", () => {
  const fetchMock = vi.fn<typeof fetch>();
  let downloads: HTMLAnchorElement[];

  beforeEach(() => {
    fetchMock.mockReset();
    downloads = [];
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal(
      "URL",
      Object.assign(URL, {
        createObjectURL: vi.fn(() => "blob:quantis/export"),
        revokeObjectURL: vi.fn(),
      }),
    );
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloads.push(this);
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function completedTravelRoutes(extra: Record<string, Handler> = {}): Record<string, Handler> {
    return {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [TRAVEL], total: 1 }),
      [reportUrl(TRAVEL.id)]: reportHandler(TRAVEL, FINDINGS),
      [executiveReportUrl(TRAVEL.id)]: (_init, url) =>
        jsonResponse(
          executiveReport({
            job_id: TRAVEL.id,
            executive_summary:
              url.searchParams.get("force") === "true"
                ? "Regenerated: the travel claims hold one executable payload."
                : "The travel claims hold one executable payload and two outlier claims.",
          }),
        ),
      ...extra,
    };
  }

  it("shows the executive report of a completed audit", async () => {
    routeFetch(fetchMock, completedTravelRoutes());

    await openDemoWorkspace();

    const reportView = await findReport(TRAVEL.filename);
    expect(
      await reportView.findByText(
        "The travel claims hold one executable payload and two outlier claims.",
      ),
    ).toBeVisible();
    expect(reportView.getByRole("heading", { name: "Executive summary" })).toBeVisible();
    const [request] = getCalls(fetchMock, executiveReportUrl(TRAVEL.id));
    expect(request?.search).toBe("");
  });

  it("offers no regeneration on a shared sample that has its model-written report", async () => {
    routeFetch(fetchMock, completedTravelRoutes());
    await openDemoWorkspace();
    const reportView = await findReport(TRAVEL.filename);

    expect(
      await reportView.findByText(
        "The travel claims hold one executable payload and two outlier claims.",
      ),
    ).toBeVisible();
    expect(TRAVEL.is_sample).toBe(true);
    expect(reportView.queryByRole("button", { name: "Regenerate report" })).not.toBeInTheDocument();
  });

  it("regenerates the executive report of the visitor's own audit with force on request", async () => {
    routeFetch(
      fetchMock,
      completedTravelRoutes({
        [`GET ${AUDITS_URL}`]: () =>
          jsonResponse({ items: [{ ...TRAVEL, is_sample: false }], total: 1 }),
      }),
    );
    await openDemoWorkspace();
    const reportView = await findReport(TRAVEL.filename);

    await userEvent.click(await reportView.findByRole("button", { name: "Regenerate report" }));

    expect(
      await reportView.findByText("Regenerated: the travel claims hold one executable payload."),
    ).toBeVisible();
    const calls = getCalls(fetchMock, executiveReportUrl(TRAVEL.id));
    expect(calls.at(-1)?.search).toBe("?force=true");
  });

  it("downloads the highlighted workbook with the access token", async () => {
    routeFetch(
      fetchMock,
      completedTravelRoutes({
        [exportUrl(TRAVEL.id)]: () =>
          workbook("FY2026_Travel_Expense_Reimbursements_audit_report.xlsx"),
      }),
    );
    await openDemoWorkspace();
    const reportView = await findReport(TRAVEL.filename);

    await userEvent.click(await reportView.findByRole("button", { name: DOWNLOAD_NAME }));

    await waitFor(() => {
      expect(downloads).toHaveLength(1);
    });
    expect(downloads[0]?.download).toBe("FY2026_Travel_Expense_Reimbursements_audit_report.xlsx");
    const exportCall = fetchMock.mock.calls.find(([target]) => requestUrl(target) === exportUrl(TRAVEL.id));
    expect(new Headers(exportCall?.[1]?.headers).get("Authorization")).toBe("Bearer access-token");
    expect(reportView.getByRole("button", { name: DOWNLOAD_NAME })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("shows that the workbook is being prepared and ignores repeated clicks", async () => {
    let finish: (() => void) | undefined;
    routeFetch(
      fetchMock,
      completedTravelRoutes({
        [exportUrl(TRAVEL.id)]: () =>
          new Promise<Response>((resolve) => {
            finish = () => {
              resolve(workbook("travel_audit_report.xlsx"));
            };
          }),
      }),
    );
    await openDemoWorkspace();
    const reportView = await findReport(TRAVEL.filename);
    await userEvent.click(await reportView.findByRole("button", { name: DOWNLOAD_NAME }));

    const busy = await reportView.findByRole("button", { name: /preparing the workbook/i });
    expect(busy).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(busy);
    expect(getCalls(fetchMock, exportUrl(TRAVEL.id))).toHaveLength(1);

    act(() => {
      finish?.();
    });

    expect(await reportView.findByRole("button", { name: DOWNLOAD_NAME })).toBeVisible();
    expect(downloads).toHaveLength(1);
  });

  it("explains why a download failed and lets the user try again", async () => {
    let attempts = 0;
    routeFetch(
      fetchMock,
      completedTravelRoutes({
        [exportUrl(TRAVEL.id)]: () => {
          attempts += 1;
          return attempts === 1
            ? errorResponse(
                409,
                "Audit job has not completed processing yet.",
                "AUDIT_JOB_NOT_COMPLETED",
              )
            : workbook("travel_audit_report.xlsx");
        },
      }),
    );
    await openDemoWorkspace();
    const reportView = await findReport(TRAVEL.filename);

    await userEvent.click(await reportView.findByRole("button", { name: DOWNLOAD_NAME }));

    expect(await reportView.findByRole("alert")).toHaveTextContent(
      "The executive report and Excel export are available once the audit has completed.",
    );
    expect(downloads).toHaveLength(0);

    await userEvent.click(reportView.getByRole("button", { name: DOWNLOAD_NAME }));

    await waitFor(() => {
      expect(downloads).toHaveLength(1);
    });
    expect(reportView.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renews an expired access token once and retries the download", async () => {
    routeFetch(fetchMock, {
      ...completedTravelRoutes(),
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [fixtureJob()], total: 1 }),
      [reportUrl(fixtureJob().id)]: reportHandler(fixtureJob(), FINDINGS),
      [executiveReportUrl(fixtureJob().id)]: () => jsonResponse(executiveReport()),
      [REFRESH_URL]: () => jsonResponse(session(false, "renewed-token")),
      [exportUrl(fixtureJob().id)]: (init) =>
        new Headers(init?.headers).get("Authorization") === "Bearer renewed-token"
          ? workbook("ledger_audit_report.xlsx")
          : errorResponse(401, "Access token has expired.", "AUTH_TOKEN_EXPIRED"),
    });
    await openStandardWorkspace();
    const reportView = await findReport(fixtureJob().filename);

    await userEvent.click(await reportView.findByRole("button", { name: DOWNLOAD_NAME }));

    await waitFor(() => {
      expect(downloads).toHaveLength(1);
    });
    expect(getCalls(fetchMock, exportUrl(fixtureJob().id))).toHaveLength(2);
  });

  it("offers no report or export while an audit is running", async () => {
    const running = runningJob();
    routeFetch(fetchMock, {
      [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [running], total: 1 }),
      [jobUrl(running.id)]: () => jsonResponse(running),
    });
    await openStandardWorkspace();

    const reportView = await findReport(running.filename);

    expect(reportView.queryByRole("button", { name: DOWNLOAD_NAME })).not.toBeInTheDocument();
    expect(reportView.queryByRole("heading", { name: "Executive summary" })).not.toBeInTheDocument();
    expect(getCalls(fetchMock, executiveReportUrl(running.id))).toHaveLength(0);
  });
});
