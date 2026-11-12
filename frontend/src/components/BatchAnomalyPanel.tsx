import { useCallback, useEffect, useId, useState } from "react";
import type { FormEvent } from "react";

import { useAuth } from "../context/AuthContext";
import {
  createTransactionBatch,
  getTransactionBatch,
  listTransactionBatches,
} from "../services/batchApi";
import { describeError } from "../services/describeError";
import type {
  BatchEvaluationStatus,
  BatchRiskTier,
  FlaggedTransactionAnomalyResponse,
  TransactionAnomalyCategory,
  TransactionBatchEvaluationResponse,
  TransactionBatchEvaluationSummaryResponse,
  TransactionItemInput,
} from "../types/batch";
import { Breakable, SampleBadge, SeverityBadge, formatCount } from "./auditLabels";
import { formatMoney } from "./ExecutiveReportPanel";
import { TextField } from "./TextField";

const POLL_INTERVAL_MS = 1_500;
// A queued batch is usually evaluated within seconds; stop asking after this many checks.
const MAX_POLLS = 120;
const MAX_TRANSACTIONS = 1_000;
const CURRENCIES = ["USD", "EUR", "GBP", "BRL"] as const;
const ACTIVE_STATUSES: ReadonlySet<BatchEvaluationStatus> = new Set(["QUEUED", "RUNNING"]);

export const CATEGORY_LABELS: Record<TransactionAnomalyCategory, string> = {
  AMOUNT_OUTLIER: "Amount outlier",
  DUPLICATE_TRANSACTION: "Duplicate payment",
  ROUND_NUMBER_SPIKE: "Round-number spike",
  THRESHOLD_SPLITTING: "Threshold splitting",
  SUSPICIOUS_DESCRIPTION_OR_INJECTION: "Suspicious text or formula",
};

const STATUS_LABELS: Record<BatchEvaluationStatus, string> = {
  QUEUED: "Queued",
  RUNNING: "Evaluating",
  COMPLETED: "Complete",
  FAILED: "Failed",
};

const TIER_LABELS: Record<BatchRiskTier, string> = {
  LOW: "Low",
  MODERATE: "Moderate",
  ELEVATED: "Elevated",
  CRITICAL: "Critical",
};

/** The scale's bands, as data-model.md defines the tiers (lower bound inclusive). */
const TIER_BANDS: { tier: BatchRiskTier; from: number; to: number; tint: string }[] = [
  { tier: "LOW", from: 0, to: 20, tint: "bg-white" },
  { tier: "MODERATE", from: 20, to: 50, tint: "bg-flag/60" },
  { tier: "ELEVATED", from: 50, to: 75, tint: "bg-alarm" },
  { tier: "CRITICAL", from: 75, to: 100, tint: "bg-error/25" },
];

const dateFormat = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
});

/** A small batch with one of each kind of irregularity, to try the evaluation quickly. */
const EXAMPLE_NAME = "October vendor payments";
const EXAMPLE_TRANSACTIONS: TransactionItemInput[] = [
  ["TX-1001", "2026-10-01T09:14:00Z", 1180.25, "Alder Industrial Supply", "Monthly supply order"],
  ["TX-1002", "2026-10-01T11:02:00Z", 1342.9, "Beacon Freight Partners", "Freight charges"],
  ["TX-1003", "2026-10-02T10:30:00Z", 1219.4, "Cobalt Software Ltd", "Software subscription"],
  ["TX-1004", "2026-10-03T08:45:00Z", 1405.75, "Delta Facilities Group", "Facilities upkeep"],
  ["TX-1005", "2026-10-06T13:20:00Z", 1288.1, "Fulcrum Office Systems", "Office equipment"],
  ["TX-1006", "2026-10-07T09:05:00Z", 1167.6, "Granite Marketing Co", "Campaign services"],
  ["TX-1007", "2026-10-08T15:40:00Z", 1350.0, "Harbor Travel Services", "Travel booking"],
  ["TX-1008", "2026-10-09T10:10:00Z", 1244.35, "Ironwood Electrical", "Wiring repairs"],
  ["TX-1009", "2026-10-13T09:00:00Z", 1311.8, "Acme Corp", "Packaging materials"],
  ["TX-1010", "2026-10-13T16:25:00Z", 1311.8, "Acme Corp", "Packaging materials"],
  ["TX-1011", "2026-10-14T11:50:00Z", 1276.45, "Juniper Data Centers", '=HYPERLINK("http://pay.example","Pay")'],
  ["TX-1012", "2026-10-15T09:35:00Z", 4890.0, "Northwind Logistics LLC", "Freight, part 1"],
  ["TX-1013", "2026-10-15T14:05:00Z", 4945.5, "Northwind Logistics LLC", "Freight, part 2"],
  ["TX-1014", "2026-10-20T10:00:00Z", 48750.25, "Keystone Legal Advisors", "Urgent wire, bypass approval"],
].map(([transaction_id, timestamp, amount, counterparty, description]) => ({
  transaction_id: String(transaction_id),
  timestamp: String(timestamp),
  amount: Number(amount),
  counterparty: String(counterparty),
  category: "Accounts Payable",
  description: String(description),
}));

function formatScore(score: number): string {
  return String(Math.round(score * 100) / 100);
}

function confidencePercent(score: number): string {
  return `${String(Math.round(score * 100))}%`;
}

/** The submission's transactions, or the reason they cannot be sent. */
function parseTransactions(text: string): TransactionItemInput[] | string {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return "The transactions are not valid JSON. Check the brackets, quotes and commas.";
  }
  if (!Array.isArray(parsed) || parsed.length === 0 || parsed.length > MAX_TRANSACTIONS) {
    return "Enter a JSON array of 1 to 1,000 transactions.";
  }
  // Each field is checked by the server, which answers 422 with the offending path.
  return parsed as TransactionItemInput[];
}

function toSummary(
  evaluation: TransactionBatchEvaluationResponse,
): TransactionBatchEvaluationSummaryResponse {
  const summary: Partial<TransactionBatchEvaluationResponse> = { ...evaluation };
  delete summary.anomalies;
  return summary as TransactionBatchEvaluationSummaryResponse;
}

const PRIMARY_BUTTON =
  "rounded-md bg-pen px-4 py-2 text-sm font-semibold text-white hover:bg-pen-deep focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70 aria-disabled:hover:bg-pen";
const SECONDARY_BUTTON =
  "rounded-md border border-ink/40 bg-white px-4 py-2 text-sm font-medium hover:border-pen hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen";

/**
 * Transaction batch screening: submit a batch of payments, list the user's evaluations (and the
 * demo samples), and read one evaluation's risk score and flagged transactions.
 */
export function BatchAnomalyPanel() {
  const { authorizedRequest } = useAuth();
  const headingId = useId();
  const [batches, setBatches] = useState<TransactionBatchEvaluationSummaryResponse[] | null>(
    null,
  );
  const [listError, setListError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, TransactionBatchEvaluationResponse>>({});
  const [detailError, setDetailError] = useState<string | null>(null);
  const [polls, setPolls] = useState(0);

  useEffect(() => {
    let cancelled = false;
    authorizedRequest(listTransactionBatches).then(
      (list) => {
        if (cancelled) {
          return;
        }
        setBatches((current) => {
          // Keep batches submitted while the list was loading.
          const known = new Set(list.items.map((item) => item.id));
          return [...(current ?? []).filter((item) => !known.has(item.id)), ...list.items];
        });
        setSelectedId((current) => current ?? list.items[0]?.id ?? null);
      },
      (error: unknown) => {
        if (!cancelled) {
          setListError(describeError(error));
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [authorizedRequest]);

  const remember = useCallback((evaluation: TransactionBatchEvaluationResponse) => {
    setDetails((current) => ({ ...current, [evaluation.id]: evaluation }));
    setBatches((current) =>
      (current ?? []).map((item) => (item.id === evaluation.id ? toSummary(evaluation) : item)),
    );
  }, []);

  const shown = selectedId === null ? null : (details[selectedId] ?? null);
  const active = shown !== null && ACTIVE_STATUSES.has(shown.status);

  // Load the selected batch's findings once.
  useEffect(() => {
    if (selectedId === null || details[selectedId] !== undefined) {
      return;
    }
    let cancelled = false;
    authorizedRequest((token) => getTransactionBatch(token, selectedId)).then(
      (evaluation) => {
        if (!cancelled) {
          remember(evaluation);
        }
      },
      (error: unknown) => {
        if (!cancelled) {
          setDetailError(describeError(error));
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [authorizedRequest, selectedId, details, remember]);

  // Follow a queued batch until the worker has evaluated it.
  useEffect(() => {
    if (shown === null || !ACTIVE_STATUSES.has(shown.status) || polls >= MAX_POLLS) {
      return;
    }
    const batchId = shown.id;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      authorizedRequest((token) => getTransactionBatch(token, batchId)).then(
        (evaluation) => {
          if (!cancelled) {
            remember(evaluation);
            setPolls((count) => count + 1);
          }
        },
        () => {
          if (!cancelled) {
            setPolls((count) => count + 1);
          }
        },
      );
    }, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [shown, polls, authorizedRequest, remember]);

  function select(id: string) {
    setSelectedId(id);
    setPolls(0);
    setDetailError(null);
  }

  function handleEvaluated(evaluation: TransactionBatchEvaluationResponse) {
    setDetails((current) => ({ ...current, [evaluation.id]: evaluation }));
    setBatches((current) => [
      toSummary(evaluation),
      ...(current ?? []).filter((item) => item.id !== evaluation.id),
    ]);
    select(evaluation.id);
  }

  return (
    <section aria-labelledby={headingId} className="mt-16 border-t-4 border-double border-ink pt-8">
      <h2 id={headingId} className="font-display text-2xl font-semibold">
        Transaction batches
      </h2>
      <p className="mt-2 max-w-[65ch] leading-relaxed">
        Screen up to 1,000 payments at a time for outliers, duplicates, round-number spikes,
        payments split under approval limits, and suspicious descriptions.
      </p>
      <div className="mt-8 grid gap-10 lg:grid-cols-[19rem_minmax(0,1fr)]">
        <div className="min-w-0 space-y-10">
          <BatchForm onEvaluated={handleEvaluated} />
          <BatchList
            batches={batches}
            error={listError}
            selectedId={selectedId}
            onSelect={select}
          />
        </div>
        {selectedId !== null && (
          <div className="min-w-0">
            {shown !== null ? (
              <BatchDetail key={shown.id} evaluation={shown} stalled={active && polls >= MAX_POLLS} />
            ) : detailError !== null ? (
              <p role="alert" className="font-medium text-error">
                {detailError}
              </p>
            ) : (
              <p>Loading the batch…</p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function BatchForm({
  onEvaluated,
}: {
  onEvaluated: (evaluation: TransactionBatchEvaluationResponse) => void;
}) {
  const { authorizedRequest } = useAuth();
  const headingId = useId();
  const nameId = useId();
  const transactionsId = useId();
  const transactionsHintId = useId();
  const currencyId = useId();
  const backgroundId = useId();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState<string>("USD");
  const [transactions, setTransactions] = useState("");
  const [background, setBackground] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  function loadExample() {
    setName(EXAMPLE_NAME);
    setTransactions(JSON.stringify(EXAMPLE_TRANSACTIONS, null, 2));
    setError(null);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) {
      return;
    }
    setNotice("");
    if (name.trim() === "") {
      setError("Enter a batch name.");
      return;
    }
    const parsed = parseTransactions(transactions);
    if (typeof parsed === "string") {
      setError(parsed);
      return;
    }
    setError(null);
    setSubmitting(true);
    const request = { batch_name: name.trim(), currency, sync: !background, transactions: parsed };
    authorizedRequest((token) => createTransactionBatch(token, request)).then(
      (evaluation) => {
        setSubmitting(false);
        setNotice(
          evaluation.status === "COMPLETED"
            ? `${evaluation.batch_name} was evaluated.`
            : `${evaluation.batch_name} was queued for evaluation.`,
        );
        onEvaluated(evaluation);
      },
      (failure: unknown) => {
        setSubmitting(false);
        setError(describeError(failure));
      },
    );
  }

  return (
    <form aria-labelledby={headingId} onSubmit={submit} noValidate className="space-y-4">
      <h3 id={headingId} className="font-display text-lg font-semibold">
        Evaluate a transaction batch
      </h3>
      <TextField
        id={nameId}
        label="Batch name"
        type="text"
        autoComplete="off"
        maxLength={255}
        value={name}
        onChange={setName}
      />
      <div>
        <label htmlFor={currencyId} className="block text-sm font-medium">
          Currency
        </label>
        <select
          id={currencyId}
          value={currency}
          onChange={(event) => {
            setCurrency(event.target.value);
          }}
          className="mt-1 block rounded-md border border-ink/50 bg-white px-3 py-2 text-base focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
        >
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {code}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={transactionsId} className="block text-sm font-medium">
          Transactions (JSON)
        </label>
        <textarea
          id={transactionsId}
          value={transactions}
          onChange={(event) => {
            setTransactions(event.target.value);
          }}
          aria-describedby={transactionsHintId}
          rows={8}
          spellCheck={false}
          className="mt-1 block w-full rounded-md border border-ink/50 bg-white px-3 py-2 text-sm leading-relaxed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
        />
        <p id={transactionsHintId} className="mt-1 text-sm leading-relaxed">
          An array of up to 1,000 objects with transaction_id, timestamp, amount and
          counterparty; category and description are optional.
        </p>
        <button type="button" onClick={loadExample} className={`mt-3 ${SECONDARY_BUTTON}`}>
          Load the example batch
        </button>
      </div>
      <div className="flex items-start gap-2">
        <input
          id={backgroundId}
          type="checkbox"
          checked={background}
          onChange={(event) => {
            setBackground(event.target.checked);
          }}
          className="mt-1 h-4 w-4 accent-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
        />
        <label htmlFor={backgroundId} className="text-sm leading-relaxed">
          Evaluate in the background
          <span className="block text-ink/75">The batch is queued and checked for you.</span>
        </label>
      </div>
      {error !== null && (
        <p role="alert" className="max-w-[60ch] font-medium text-error">
          {error}
        </p>
      )}
      {notice !== "" && (
        <p role="status" className="max-w-[60ch] text-sm font-medium">
          {notice}
        </p>
      )}
      <button type="submit" aria-disabled={submitting} className={PRIMARY_BUTTON}>
        {submitting ? "Evaluating…" : "Evaluate batch"}
      </button>
    </form>
  );
}

function BatchList({
  batches,
  error,
  selectedId,
  onSelect,
}: {
  batches: TransactionBatchEvaluationSummaryResponse[] | null;
  error: string | null;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <nav aria-label="Evaluated batches">
      <h3 className="font-display text-lg font-semibold">Evaluated batches</h3>
      {error !== null && (
        <p role="alert" className="mt-3 font-medium text-error">
          {error}
        </p>
      )}
      {error === null && batches === null && <p className="mt-3">Loading your batches…</p>}
      {batches?.length === 0 && (
        <p className="mt-3 max-w-[40ch]">
          No batches yet. Load the example batch above to see how screening works.
        </p>
      )}
      {batches !== null && batches.length > 0 && (
        <ul className="mt-3 border-t border-rule">
          {batches.map((batch) => (
            <li key={batch.id} className="border-b border-rule">
              <button
                type="button"
                aria-current={batch.id === selectedId ? "true" : undefined}
                onClick={() => {
                  onSelect(batch.id);
                }}
                className="block w-full border-l-4 border-transparent py-3 pr-2 pl-3 text-left hover:bg-white/70 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-[current=true]:border-pen aria-[current=true]:bg-white"
              >
                <span className="block font-medium [overflow-wrap:anywhere]">
                  <Breakable text={batch.batch_name} />
                </span>
                <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                  {batch.is_sample && <SampleBadge />}
                  {batch.status === "COMPLETED" ? (
                    <span>
                      {TIER_LABELS[batch.risk_tier]} risk, {formatCount(batch.anomaly_count)}{" "}
                      {batch.anomaly_count === 1 ? "finding" : "findings"}
                    </span>
                  ) : (
                    <span className={batch.status === "FAILED" ? "font-medium text-error" : ""}>
                      {STATUS_LABELS[batch.status]}
                    </span>
                  )}
                  <span className="text-ink/70">{dateFormat.format(new Date(batch.created_at))}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}

function BatchDetail({
  evaluation,
  stalled,
}: {
  evaluation: TransactionBatchEvaluationResponse;
  stalled: boolean;
}) {
  const headingId = useId();
  const findingsId = useId();
  const completed = evaluation.status === "COMPLETED";

  return (
    <section aria-labelledby={headingId} className="min-w-0">
      <h3
        id={headingId}
        className="font-display text-2xl font-semibold [overflow-wrap:anywhere]"
      >
        <Breakable text={evaluation.batch_name} />
      </h3>
      <p className="mt-1 text-sm text-ink/80">
        {formatCount(evaluation.total_transactions)}{" "}
        {evaluation.total_transactions === 1 ? "transaction" : "transactions"} in{" "}
        {evaluation.currency}, submitted {dateFormat.format(new Date(evaluation.created_at))}
      </p>

      {ACTIVE_STATUSES.has(evaluation.status) && (
        <p role="status" className="mt-6 max-w-[60ch]">
          {evaluation.status === "QUEUED" ? "Queued for evaluation." : "Evaluation in progress."}{" "}
          {stalled
            ? "It is taking longer than usual; select the batch again later."
            : "The result appears here when it is ready."}
        </p>
      )}

      {evaluation.status === "FAILED" && (
        <p role="alert" className="mt-6 max-w-[60ch] font-medium text-error">
          {evaluation.error_message ?? "The batch could not be evaluated. Submit it again."}
        </p>
      )}

      {completed && (
        <>
          <RiskScale score={evaluation.batch_risk_score} tier={evaluation.risk_tier} />

          <dl className="mt-6 grid max-w-xl grid-cols-2 gap-x-8 gap-y-4 sm:grid-cols-3">
            <div>
              <dt className="text-sm">Volume screened</dt>
              <dd className="mt-1 font-display text-xl tabular-nums [overflow-wrap:anywhere]">
                {formatMoney(evaluation.total_monetary_volume, evaluation.currency)}
              </dd>
            </div>
            <div>
              <dt className="text-sm">Exposure in flagged payments</dt>
              <dd className="mt-1 inline-block border-b-4 border-double border-ink pb-0.5 font-display text-xl tabular-nums [overflow-wrap:anywhere]">
                {formatMoney(evaluation.total_anomalous_exposure, evaluation.currency)}
              </dd>
            </div>
            <div>
              <dt className="text-sm">Flagged transactions</dt>
              <dd className="mt-1 font-display text-xl tabular-nums">
                {formatCount(evaluation.anomaly_count)}
              </dd>
            </div>
          </dl>

          <p className="mt-6 max-w-[65ch] leading-relaxed">{evaluation.summary_narrative}</p>
          <p className="mt-3 max-w-[65ch] text-sm leading-relaxed">
            {evaluation.is_fallback ? (
              <span className="inline-block rounded-sm px-1.5 py-0.5 font-medium ring-1 ring-rule ring-inset">
                Assessed by the Quantis rules engine; the AI advisor was not used.
              </span>
            ) : (
              <span className="inline-block rounded-sm bg-pen px-1.5 py-0.5 font-medium text-white">
                AI-enriched by {evaluation.model_name}
              </span>
            )}{" "}
            Totals, exposure and the list of flagged transactions are always computed by
            deterministic rules.
          </p>

          <h4 id={findingsId} className="mt-8 font-display text-lg font-semibold">
            Flagged transactions
          </h4>
          {evaluation.anomalies.length === 0 ? (
            <p className="mt-2 max-w-[65ch]">No transactions were flagged in this batch.</p>
          ) : (
            <ul aria-labelledby={findingsId} className="mt-3 divide-y divide-rule border-y border-rule">
              {evaluation.anomalies.map((finding) => (
                <FindingItem key={finding.id} finding={finding} currency={evaluation.currency} />
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

/** The batch score on a ruled 0–100 scale whose bands are the four risk tiers. */
function RiskScale({ score, tier }: { score: number; tier: BatchRiskTier }) {
  const labelId = useId();
  const position = Math.min(100, Math.max(0, score));
  const label = `${TIER_LABELS[tier]} risk`;

  return (
    <div className="mt-6 max-w-xl">
      <p id={labelId} className="text-sm">
        Batch risk score
      </p>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-3">
        <span className="font-display text-5xl tabular-nums">{formatScore(score)}</span>
        <span className="text-sm text-ink/75">out of 100</span>
        <span className="font-semibold">{label}</span>
      </p>
      <div
        role="meter"
        aria-labelledby={labelId}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={score}
        aria-valuetext={`${formatScore(score)} out of 100, ${label.toLowerCase()}`}
        className="relative mt-3 h-4 border border-ink"
      >
        <div aria-hidden="true" className="flex h-full">
          {TIER_BANDS.map((band) => (
            <div
              key={band.tier}
              className={`h-full border-r border-ink/30 last:border-r-0 ${band.tint}`}
              style={{ width: `${String(band.to - band.from)}%` }}
            />
          ))}
        </div>
        {/* The pen stroke: where the score falls on the scale. */}
        <div
          aria-hidden="true"
          className="absolute -top-1.5 -bottom-1.5 w-1 -translate-x-1/2 bg-ink"
          style={{ left: `${String(position)}%` }}
        />
      </div>
      <div aria-hidden="true" className="relative mt-1 h-4 text-xs tabular-nums text-ink/75">
        {[0, 20, 50, 75, 100].map((tick) => (
          <span
            key={tick}
            className={`absolute ${tick === 0 ? "" : tick === 100 ? "-translate-x-full" : "-translate-x-1/2"}`}
            style={{ left: `${String(tick)}%` }}
          >
            {tick}
          </span>
        ))}
      </div>
    </div>
  );
}

function FindingItem({
  finding,
  currency,
}: {
  finding: FlaggedTransactionAnomalyResponse;
  currency: string;
}) {
  const headingId = useId();
  const confidenceId = useId();
  const flagsId = useId();
  const percent = confidencePercent(finding.confidence_score);

  return (
    <li aria-labelledby={headingId} className="py-4">
      <h5 id={headingId} className="font-semibold [overflow-wrap:anywhere]">
        Row {finding.row_index}{" "}
        <span className="font-normal">
          <Breakable text={finding.transaction_id} />
        </span>
      </h5>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <SeverityBadge severity={finding.severity} />
        <span>{CATEGORY_LABELS[finding.anomaly_category]}</span>
        <span className="tabular-nums">{formatMoney(finding.amount, currency)}</span>
        <span className="[overflow-wrap:anywhere]">{finding.counterparty}</span>
      </p>
      <div className="mt-2 flex items-center gap-3 text-sm">
        <span id={confidenceId}>Confidence</span>
        <div
          role="meter"
          aria-labelledby={confidenceId}
          aria-valuemin={0}
          aria-valuemax={1}
          aria-valuenow={finding.confidence_score}
          aria-valuetext={percent}
          className="h-1.5 w-24 bg-rule"
        >
          <div className="h-full bg-ink" style={{ width: percent }} />
        </div>
        <span aria-hidden="true" className="tabular-nums">
          {percent}
        </span>
      </div>
      <p className="mt-2 max-w-[65ch] leading-relaxed">{finding.explanation}</p>
      <p id={flagsId} className="sr-only">
        Audit flags
      </p>
      <ul aria-labelledby={flagsId} className="mt-2 flex flex-wrap gap-1.5">
        {finding.audit_flags.map((flag) => (
          <li
            key={flag}
            className="rounded-sm bg-white px-1.5 py-0.5 text-xs ring-1 ring-rule ring-inset [overflow-wrap:anywhere]"
          >
            <Breakable text={flag} />
          </li>
        ))}
      </ul>
    </li>
  );
}
