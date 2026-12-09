import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import { API_BASE_URL } from "../src/types/auth";
import type { ErrorResponse, TokenResponse } from "../src/types/auth";
import type {
  TransactionBatchCreateRequest,
  TransactionBatchEvaluationResponse,
} from "../src/types/batch";
import {
  batchEvaluation,
  CARD_SAMPLE_ID,
  cardSample,
  flagged,
  SUBMITTED_ID,
  summaryOf,
  WIRE_SAMPLE_ID,
} from "./batchFixtures";
import { fullText } from "./textMatchers";

const DEMO_URL = `${API_BASE_URL}/api/v1/auth/demo`;
const LOGIN_URL = `${API_BASE_URL}/api/v1/auth/login`;
const AUDITS_URL = `${API_BASE_URL}/api/v1/audits`;
const BATCHES_URL = `${API_BASE_URL}/api/v1/batches`;

type FetchMock = ReturnType<typeof vi.fn<typeof fetch>>;
type Handler = (init: RequestInit | undefined, url: URL) => Response | Promise<Response>;

function session(isDemo: boolean): TokenResponse {
  const timestamp = new Date().toISOString();
  return {
    access_token: "access-token",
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

/** Answers by "METHOD url" or bare url; anything unexpected fails instead of hanging. */
function routeFetch(fetchMock: FetchMock, routes: Record<string, Handler>): void {
  const table: Record<string, Handler> = {
    [DEMO_URL]: () => jsonResponse(session(true)),
    [LOGIN_URL]: () => jsonResponse(session(false)),
    [`GET ${AUDITS_URL}`]: () => jsonResponse({ items: [], total: 0 }),
    [`GET ${BATCHES_URL}`]: () => jsonResponse({ items: [], total: 0 }),
    ...routes,
  };
  fetchMock.mockImplementation((input, init) => {
    const url = new URL(requestUrl(input));
    const path = `${url.origin}${url.pathname}`;
    const handler = table[`${init?.method ?? "GET"} ${path}`] ?? table[path];
    if (handler === undefined) {
      return Promise.reject(new Error(`unexpected request to ${url.href}`));
    }
    return Promise.resolve(handler(init, url));
  });
}

function samplesRoutes(): Record<string, Handler> {
  return {
    [`GET ${BATCHES_URL}`]: () =>
      jsonResponse({ items: [summaryOf(batchEvaluation()), summaryOf(cardSample())], total: 2 }),
    [`GET ${BATCHES_URL}/${WIRE_SAMPLE_ID}`]: () => jsonResponse(batchEvaluation()),
    [`GET ${BATCHES_URL}/${CARD_SAMPLE_ID}`]: () => jsonResponse(cardSample()),
  };
}

function submitted(
  overrides: Partial<TransactionBatchEvaluationResponse> = {},
): TransactionBatchEvaluationResponse {
  return batchEvaluation({
    id: SUBMITTED_ID,
    user_id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
    is_sample: false,
    batch_name: "October vendor payments",
    evaluation_mode: "INTELLIGENT",
    is_fallback: false,
    model_name: "gemini-2.5-flash",
    batch_risk_score: 64.5,
    risk_tier: "ELEVATED",
    total_transactions: 14,
    anomaly_count: 1,
    created_at: new Date().toISOString(),
    anomalies: [
      flagged({
        batch_evaluation_id: SUBMITTED_ID,
        transaction_id: "TX-0013",
        row_index: 13,
        confidence_score: 0.97,
        audit_flags: ["SUSPICIOUS_DESCRIPTION_OR_INJECTION", "SPREADSHEET_FORMULA_PAYLOAD"],
        explanation: "The description carries an executable spreadsheet formula payload.",
      }),
    ],
    ...overrides,
  });
}

async function openDemoWorkspace(): Promise<void> {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));
  await screen.findByRole("heading", { name: /sample audit workspace/i });
  await userEvent.click(screen.getByRole("tab", { name: /transaction batches/i }));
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
  await userEvent.click(screen.getByRole("tab", { name: /transaction batches/i }));
}

async function openBatchDrawer(): Promise<void> {
  if (screen.queryByRole("form", { name: /evaluate a transaction batch/i }) === null) {
    await userEvent.click(screen.getByRole("button", { name: /\+ new batch/i }));
  }
}

function batchList() {
  return within(screen.getByRole("navigation", { name: /evaluated batches/i }));
}

function batchForm() {
  return within(screen.getByRole("form", { name: /evaluate a transaction batch/i }));
}

function postCalls(fetchMock: FetchMock): Parameters<typeof fetch>[] {
  return fetchMock.mock.calls.filter(
    ([target, init]) => requestUrl(target) === BATCHES_URL && init?.method === "POST",
  );
}

function sentBatch(call: Parameters<typeof fetch> | undefined): TransactionBatchCreateRequest {
  const body = call?.[1]?.body;
  if (typeof body !== "string") {
    throw new Error("expected a JSON body");
  }
  return JSON.parse(body) as TransactionBatchCreateRequest;
}

async function replaceTransactions(json: string): Promise<void> {
  const field = batchForm().getByLabelText(/transactions \(json\)/i);
  await userEvent.clear(field);
  // userEvent.type treats braces and brackets as key descriptors; paste the text instead.
  await userEvent.click(field);
  await userEvent.paste(json);
}

describe("transaction batch anomaly panel", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("lists the demo sample batches and opens the newest", async () => {
    routeFetch(fetchMock, samplesRoutes());
    await openDemoWorkspace();

    const list = batchList();
    expect(await list.findByRole("button", { name: /Q4_2026_Wire_Disbursements_Batch/ })).toBeVisible();
    expect(list.getByRole("button", { name: /FY2026_Corporate_Card_Settlements/ })).toBeVisible();
    expect(list.getAllByText("Sample")).toHaveLength(2);

    const detail = await screen.findByRole("region", { name: /Q4_2026_Wire_Disbursements_Batch/ });
    const meter = within(detail).getByRole("meter", { name: /batch risk score/i });
    expect(meter).toHaveAttribute("aria-valuenow", "92.55");
    expect(meter).toHaveAttribute("aria-valuemin", "0");
    expect(meter).toHaveAttribute("aria-valuemax", "100");
    expect(meter).toHaveAttribute("aria-valuetext", "92.55 out of 100, critical risk");
    expect(within(detail).getByText("Critical risk")).toBeVisible();
    expect(within(detail).getByText(/rules engine/i)).toBeVisible();
    expect(within(detail).getByText(fullText("$202,556.80"))).toBeVisible();
    expect(within(detail).getByText(fullText("$348,088.33"))).toBeVisible();
  });

  it("shows each flagged transaction with its severity, confidence, flags and explanation", async () => {
    routeFetch(fetchMock, samplesRoutes());
    await openDemoWorkspace();

    const findings = await screen.findByRole("list", { name: /flagged transactions/i });
    const items = within(findings).getAllByRole("listitem", { name: /^row /i });
    expect(items).toHaveLength(2);
    const first = within(items[0] as HTMLElement);
    expect(first.getByRole("heading", { name: /row 12/i })).toHaveTextContent("WIRE-2026Q4-0012");
    expect(first.getByText("Critical")).toBeVisible();
    expect(first.getByText(/suspicious text or formula/i)).toBeVisible();
    const confidence = first.getByRole("meter", { name: /confidence/i });
    expect(confidence).toHaveAttribute("aria-valuenow", "0.95");
    expect(confidence).toHaveAttribute("aria-valuetext", "95%");
    const flags = first.getByRole("list", { name: /audit flags/i });
    const flagItem = within(flags).getByTitle("FORMULA_INJECTION_PREFIX");
    expect(flagItem).toBeVisible();
    expect(flagItem).toHaveTextContent("Formula injection prefix");
    expect(first.getByText(/spreadsheet formula trigger/i)).toBeVisible();
    expect(within(items[1] as HTMLElement).getByText("High")).toBeVisible();
  });

  it("opens another batch when it is selected", async () => {
    routeFetch(fetchMock, samplesRoutes());
    await openDemoWorkspace();
    await screen.findByRole("region", { name: /Q4_2026_Wire_Disbursements_Batch/ });

    await userEvent.click(
      batchList().getByRole("button", { name: /FY2026_Corporate_Card_Settlements/ }),
    );

    const detail = await screen.findByRole("region", { name: /FY2026_Corporate_Card_Settlements/ });
    expect(within(detail).getByRole("meter", { name: /batch risk score/i })).toHaveAttribute(
      "aria-valuenow",
      "25.02",
    );
    expect(within(detail).getByText("Moderate risk")).toBeVisible();
    expect(within(detail).getByRole("heading", { name: /row 16/i })).toBeVisible();
    expect(
      batchList().getByRole("button", { name: /FY2026_Corporate_Card_Settlements/ }),
    ).toHaveAttribute("aria-current", "true");
  });

  it("invites a standard user without batches to evaluate one", async () => {
    routeFetch(fetchMock, {});
    await openStandardWorkspace();

    expect(await screen.findByText(/no batches yet/i)).toBeVisible();
  });

  it("submits the example batch for a synchronous evaluation and shows the AI-enriched result", async () => {
    routeFetch(fetchMock, {
      [`POST ${BATCHES_URL}`]: () => jsonResponse(submitted(), { status: 201 }),
    });
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    const name = batchForm().getByLabelText(/batch name/i);
    await userEvent.clear(name);
    await userEvent.type(name, "October vendor payments");
    // Background evaluation is the default; a synchronous one is asked for by unchecking it.
    await userEvent.click(batchForm().getByLabelText(/evaluate in the background/i));
    expect(batchForm().getByLabelText(/evaluate in the background/i)).not.toBeChecked();
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    const [call] = postCalls(fetchMock);
    expect(new Headers(call?.[1]?.headers).get("Authorization")).toBe("Bearer access-token");
    const sent = sentBatch(call);
    expect(sent.batch_name).toBe("October vendor payments");
    expect(sent.sync).toBe(true);
    expect(sent.transactions.length).toBeGreaterThan(0);

    const detail = await screen.findByRole("region", { name: /October vendor payments/ });
    expect(within(detail).getByRole("meter", { name: /batch risk score/i })).toHaveAttribute(
      "aria-valuenow",
      "64.5",
    );
    expect(within(detail).getByText("Elevated risk")).toBeVisible();
    expect(within(detail).getByText(/AI-enriched by gemini-2\.5-flash/i)).toBeVisible();
    expect(within(detail).getByTitle("SPREADSHEET_FORMULA_PAYLOAD")).toBeVisible();
    expect(within(detail).getByRole("meter", { name: /confidence/i })).toHaveAttribute(
      "aria-valuetext",
      "97%",
    );
    expect(
      batchList().getByRole("button", { name: /October vendor payments/ }),
    ).toHaveAttribute("aria-current", "true");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("evaluates in the background unless asked otherwise", async () => {
    // A synchronous evaluation can outlast the browser's wait during a Vertex AI outage.
    routeFetch(fetchMock, {
      [`POST ${BATCHES_URL}`]: () =>
        jsonResponse(submitted({ status: "QUEUED", anomalies: [], completed_at: null }), {
          status: 202,
        }),
    });
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    const background = batchForm().getByLabelText(/evaluate in the background/i);
    expect(background).toBeChecked();
    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    expect(sentBatch(postCalls(fetchMock)[0]).sync).toBe(false);
    expect(postCalls(fetchMock)).toHaveLength(1);
  });

  it("queues a background evaluation and follows it until it completes", { timeout: 10_000 }, async () => {
    let reads = 0;
    routeFetch(fetchMock, {
      [`POST ${BATCHES_URL}`]: () =>
        jsonResponse(
          submitted({
            status: "QUEUED",
            anomalies: [],
            anomaly_count: 0,
            batch_risk_score: 0,
            risk_tier: "LOW",
            completed_at: null,
          }),
          { status: 202 },
        ),
      [`GET ${BATCHES_URL}/${SUBMITTED_ID}`]: () => {
        reads += 1;
        return jsonResponse(reads === 1 ? submitted({ status: "RUNNING", anomalies: [] }) : submitted());
      },
    });
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    expect(sentBatch(postCalls(fetchMock)[0]).sync).toBe(false);
    const detail = await screen.findByRole("region", { name: /October vendor payments/ });
    expect(within(detail).getByText(/queued/i)).toBeVisible();
    expect(await within(detail).findByText(/AI-enriched/i, {}, { timeout: 6000 })).toBeVisible();
    expect(within(detail).getByRole("heading", { name: /row 13/i })).toBeVisible();
    // A completed batch is not checked again.
    await new Promise((resolve) => setTimeout(resolve, 2_000));
    expect(reads).toBe(2);
  });

  it("adds a submitted batch above the demo samples", async () => {
    routeFetch(fetchMock, {
      ...samplesRoutes(),
      [`POST ${BATCHES_URL}`]: () => jsonResponse(submitted(), { status: 201 }),
    });
    await openDemoWorkspace();
    await screen.findByRole("region", { name: /Q4_2026_Wire_Disbursements_Batch/ });
    await openBatchDrawer();

    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    await screen.findByRole("region", { name: /October vendor payments/ });
    const names = batchList()
      .getAllByRole("button")
      .map((button) => button.textContent);
    expect(names).toHaveLength(3);
    expect(names[0]).toMatch(/October vendor payments/);
    expect(names[1]).toMatch(/Q4_2026_Wire_Disbursements_Batch/);
    expect(names[2]).toMatch(/FY2026_Corporate_Card_Settlements/);
  });

  it("refuses transactions that are not a JSON array without calling the server", async () => {
    routeFetch(fetchMock, {});
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    await userEvent.type(batchForm().getByLabelText(/batch name/i), "Broken batch");
    await replaceTransactions("{ not json");
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    expect(batchForm().getByRole("alert")).toHaveTextContent(/not valid JSON/i);
    await replaceTransactions("[]");
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));
    expect(batchForm().getByRole("alert")).toHaveTextContent(/1 to 1,000 transactions/i);
    expect(postCalls(fetchMock)).toHaveLength(0);
  });

  it("shows the server's validation error", async () => {
    routeFetch(fetchMock, {
      [`POST ${BATCHES_URL}`]: () =>
        errorResponse(
          422,
          "body.transactions.0.amount: Input should be a finite number",
          "VALIDATION_ERROR",
        ),
    });
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    expect(await batchForm().findByRole("alert")).toHaveTextContent(
      "body.transactions.0.amount: Input should be a finite number",
    );
    expect(batchForm().getByRole("button", { name: /evaluate batch/i })).toHaveAttribute(
      "aria-disabled",
      "false",
    );
  });

  it("explains the hourly limit when a submission is refused", async () => {
    routeFetch(fetchMock, {
      [`POST ${BATCHES_URL}`]: () =>
        errorResponse(
          429,
          "Too many transaction batch submissions. Try again later.",
          "BATCH_EVALUATION_RATE_LIMITED",
          { "Retry-After": "1800" },
        ),
    });
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    expect(await batchForm().findByRole("alert")).toHaveTextContent(
      "You have submitted too many transaction batches. Try again in about 30 minutes.",
    );
  });

  it("attests a clean batch without findings", async () => {
    routeFetch(fetchMock, {
      [`POST ${BATCHES_URL}`]: () =>
        jsonResponse(
          submitted({
            evaluation_mode: "DETERMINISTIC_FALLBACK",
            is_fallback: true,
            model_name: "deterministic-fallback-v1",
            anomalies: [],
            anomaly_count: 0,
            batch_risk_score: 0,
            risk_tier: "LOW",
            total_anomalous_exposure: 0,
            summary_narrative: "Clean batch attestation: none of the 14 transactions matched.",
          }),
          { status: 201 },
        ),
    });
    await openStandardWorkspace();
    await screen.findByText(/no batches yet/i);
    await openBatchDrawer();

    await userEvent.click(batchForm().getByRole("button", { name: /load the example batch/i }));
    await userEvent.click(batchForm().getByRole("button", { name: /evaluate batch/i }));

    const detail = await screen.findByRole("region", { name: /October vendor payments/ });
    expect(within(detail).getByText(/clean batch attestation/i)).toBeVisible();
    expect(within(detail).getByText(/no transactions were flagged/i)).toBeVisible();
    expect(within(detail).getByText("Low risk")).toBeVisible();
  });

  it("reports a failed queued evaluation", async () => {
    routeFetch(fetchMock, {
      [`GET ${BATCHES_URL}`]: () =>
        jsonResponse({
          items: [
            summaryOf(
              submitted({
                status: "FAILED",
                error_message: "The queued transaction batch could not be read. Submit it again.",
              }),
            ),
          ],
          total: 1,
        }),
      [`GET ${BATCHES_URL}/${SUBMITTED_ID}`]: () =>
        jsonResponse(
          submitted({
            status: "FAILED",
            anomalies: [],
            error_message: "The queued transaction batch could not be read. Submit it again.",
          }),
        ),
    });
    await openStandardWorkspace();

    const detail = await screen.findByRole("region", { name: /October vendor payments/ });
    await waitFor(() => {
      expect(within(detail).getByText(/could not be read/i)).toBeVisible();
    });
    expect(within(detail).queryByRole("meter", { name: /batch risk score/i })).toBeNull();
  });
});
