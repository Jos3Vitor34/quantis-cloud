import { requestJson } from "./authApi";
import { API_BASE_URL } from "../types/auth";
import type {
  TransactionBatchCreateRequest,
  TransactionBatchEvaluationListResponse,
  TransactionBatchEvaluationResponse,
} from "../types/batch";

const BATCHES_URL = `${API_BASE_URL}/api/v1/batches`;
// A synchronous evaluation may wait for a report slot, then try Vertex AI three times (35 s each,
// plus backoff): about 106.5 s before the deterministic fallback.
const EVALUATION_TIMEOUT_MS = 150_000;

function authorized(accessToken: string): RequestInit {
  return { method: "GET", headers: { Authorization: `Bearer ${accessToken}` } };
}

/**
 * Submits a batch of 1 to 1,000 transactions: 201 with the completed evaluation (`sync`, the
 * default) or 202 with the QUEUED batch (`sync: false`). 429 `BATCH_EVALUATION_RATE_LIMITED`
 * (with Retry-After) past 10 submissions per hour. Call it through `authorizedRequest`.
 */
export function createTransactionBatch(
  accessToken: string,
  request: TransactionBatchCreateRequest,
): Promise<TransactionBatchEvaluationResponse> {
  return requestJson<TransactionBatchEvaluationResponse>(
    BATCHES_URL,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
    EVALUATION_TIMEOUT_MS,
  );
}

/** The user's batch evaluations, newest first (demo sessions also get the two samples). */
export function listTransactionBatches(
  accessToken: string,
): Promise<TransactionBatchEvaluationListResponse> {
  return requestJson<TransactionBatchEvaluationListResponse>(BATCHES_URL, authorized(accessToken));
}

/** One batch with its flagged transactions; 404 `BATCH_EVALUATION_NOT_FOUND` if not the user's. */
export function getTransactionBatch(
  accessToken: string,
  batchId: string,
): Promise<TransactionBatchEvaluationResponse> {
  return requestJson<TransactionBatchEvaluationResponse>(
    `${BATCHES_URL}/${encodeURIComponent(batchId)}`,
    authorized(accessToken),
  );
}
