import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../src/services/authApi";
import {
  createTransactionBatch,
  getTransactionBatch,
  listTransactionBatches,
} from "../src/services/batchApi";
import { API_BASE_URL } from "../src/types/auth";
import type { TransactionBatchCreateRequest } from "../src/types/batch";

const BATCHES_URL = `${API_BASE_URL}/api/v1/batches`;
const BATCH_ID = "e7364dc6-fc13-5529-8cb6-8b7abea39fbd";

const REQUEST: TransactionBatchCreateRequest = {
  batch_name: "October disbursements",
  currency: "USD",
  sync: true,
  transactions: [
    {
      transaction_id: "TX-0001",
      timestamp: "2026-10-01T10:00:00Z",
      amount: 1200.5,
      counterparty: "Acme Corp",
      category: "Supplies",
      description: "Monthly supply order",
    },
  ],
};

describe("transaction batch client", () => {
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
    vi.useRealTimers();
  });

  function lastCall(): { url: string; init: RequestInit | undefined } {
    const call = fetchMock.mock.calls.at(-1);
    if (call === undefined) {
      throw new Error("fetch was not called");
    }
    const [input, init] = call;
    return {
      url: typeof input === "string" ? input : input instanceof URL ? input.href : input.url,
      init,
    };
  }

  it("submits a batch as JSON with the access token", async () => {
    await expect(createTransactionBatch("token-1", REQUEST)).resolves.toEqual({ ok: true });

    const { url, init } = lastCall();
    expect(url).toBe(BATCHES_URL);
    expect(init?.method).toBe("POST");
    const headers = new Headers(init?.headers);
    expect(headers.get("Authorization")).toBe("Bearer token-1");
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(typeof init?.body).toBe("string");
    expect(JSON.parse(init?.body as string)).toEqual(REQUEST);
  });

  it("lists the user's batches with the access token", async () => {
    await expect(listTransactionBatches("token-1")).resolves.toEqual({ ok: true });

    const { url, init } = lastCall();
    expect(url).toBe(BATCHES_URL);
    expect(init?.method ?? "GET").toBe("GET");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer token-1");
  });

  it("reads one batch", async () => {
    await getTransactionBatch("token-1", BATCH_ID);

    const { url, init } = lastCall();
    expect(url).toBe(`${BATCHES_URL}/${BATCH_ID}`);
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer token-1");
  });

  it("escapes the batch id in the path", async () => {
    await getTransactionBatch("token-1", "../me");

    expect(lastCall().url).toBe(`${BATCHES_URL}/..%2Fme`);
  });

  it("rejects a refused submission with the error code and Retry-After", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: "Too many transaction batch submissions. Try again later.",
          error_code: "BATCH_EVALUATION_RATE_LIMITED",
        }),
        { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "1800" } },
      ),
    );

    const failure = createTransactionBatch("token-1", REQUEST);

    await expect(failure).rejects.toBeInstanceOf(ApiError);
    await expect(failure).rejects.toMatchObject({
      status: 429,
      errorCode: "BATCH_EVALUATION_RATE_LIMITED",
      retryAfterSeconds: 1800,
    });
  });

  it("rejects another tenant's batch with BATCH_EVALUATION_NOT_FOUND", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: "Transaction batch evaluation not found.",
          error_code: "BATCH_EVALUATION_NOT_FOUND",
        }),
        { status: 404, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(getTransactionBatch("token-1", BATCH_ID)).rejects.toMatchObject({
      status: 404,
      errorCode: "BATCH_EVALUATION_NOT_FOUND",
    });
  });

  it("waits up to 150 s for a synchronous evaluation, which may retry Vertex AI three times", async () => {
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

    const pending = createTransactionBatch("token-1", REQUEST).catch((error: unknown) => error);
    await vi.advanceTimersByTimeAsync(149_999);
    expect(signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    expect(signal?.aborted).toBe(true);
    await expect(pending).resolves.toBeInstanceOf(ApiError);
  });
});
