import { useCallback, useEffect, useId, useState } from "react";
import type { FormEvent } from "react";

import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import {
  batchTextLang,
  localizeAuditFlag,
  localizeBatchEvaluation,
} from "../i18n/localizeRules";
import type { Locale, Messages } from "../i18n/messages";
import {
  createTransactionBatch,
  getTransactionBatch,
  listTransactionBatches,
} from "../services/batchApi";
import { describeError } from "../services/describeError";
import type { ProseLanguage } from "../types/audit";
import type {
  BatchEvaluationStatus,
  BatchRiskTier,
  FlaggedTransactionAnomalyResponse,
  TransactionBatchEvaluationResponse,
  TransactionBatchEvaluationSummaryResponse,
  TransactionItemInput,
} from "../types/batch";
import { Breakable, SampleBadge, SeverityBadge } from "./auditLabels";
import { TextField } from "./TextField";
import { JudgementChip, lifecycleOf, ProvenanceTag, StatusMark, tierRank } from "./ui/Badges";
import { Button } from "./ui/Button";
import { FIELD, FIELD_LABEL, RAIL_HEADING, RAIL_ITEM } from "./ui/controls";
import { cx } from "./ui/cx";
import { KeyFigure } from "./ui/KeyFigure";
import { MasterDetail } from "./ui/MasterDetail";
import { SectionIcon } from "./ui/SectionIcon";
import { SlideOver } from "./ui/SlideOver";
import { Identifier, Inset, Panel } from "./ui/Surface";
import { SECTION_IDS } from "./WorkspaceOutline";

const POLL_INTERVAL_MS = 1_500;
// A queued batch is usually evaluated within seconds; stop asking after this many checks.
const MAX_POLLS = 120;
const MAX_TRANSACTIONS = 1_000;
const CURRENCIES = ["USD", "EUR", "GBP", "BRL"] as const;
const ACTIVE_STATUSES: ReadonlySet<BatchEvaluationStatus> = new Set(["QUEUED", "RUNNING"]);

/**
 * The scale's bands, as data-model.md defines the tiers (lower bound inclusive), tinted like the
 * judgement chips of the same rank.
 */
const TIER_BANDS: { tier: BatchRiskTier; from: number; to: number; tint: string }[] = [
  { tier: "LOW", from: 0, to: 20, tint: "bg-surface" },
  { tier: "MODERATE", from: 20, to: 50, tint: "bg-flag/60" },
  { tier: "ELEVATED", from: 50, to: 75, tint: "bg-alarm" },
  { tier: "CRITICAL", from: 75, to: 100, tint: "bg-error/25" },
];


/** A small batch with one of each kind of irregularity, to try the evaluation quickly. */
const EXAMPLE_NAME = "October vendor payments";
const EXAMPLE_TRANSACTIONS: TransactionItemInput[] = [
  ["TX-1001", "2026-10-01T09:14:00Z", 3180.25, "Alder Industrial Supply", "Monthly supply order"],
  ["TX-1002", "2026-10-01T11:02:00Z", 2342.9, "Beacon Freight Partners", "Freight charges"],
  ["TX-1003", "2026-10-02T10:30:00Z", 3919.4, "Cobalt Software Ltd", "Software subscription"],
  ["TX-1004", "2026-10-03T08:45:00Z", 2605.75, "Delta Facilities Group", "Facilities upkeep"],
  ["TX-1005", "2026-10-06T13:20:00Z", 4088.1, "Fulcrum Office Systems", "Office equipment"],
  ["TX-1006", "2026-10-07T09:05:00Z", 2767.6, "Granite Marketing Co", "Campaign services"],
  ["TX-1007", "2026-10-08T15:40:00Z", 3550.0, "Harbor Travel Services", "Travel booking"],
  ["TX-1008", "2026-10-09T10:10:00Z", 2944.35, "Ironwood Electrical", "Wiring repairs"],
  ["TX-1009", "2026-10-13T09:00:00Z", 3311.8, "Acme Corp", "Packaging materials"],
  ["TX-1010", "2026-10-13T16:25:00Z", 3311.8, "Acme Corp", "Packaging materials"],
  ["TX-1011", "2026-10-14T11:50:00Z", 2876.45, "Juniper Data Centers", '=HYPERLINK("http://pay.example","Pay")'],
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

function formatScore(score: number, locale: Locale): string {
  const text = String(Math.round(score * 100) / 100);
  return locale === "en" ? text : text.replace(".", ",");
}

function confidencePercent(score: number): string {
  return `${String(Math.round(score * 100))}%`;
}

/** Why a submission cannot be sent; kept as data and worded at render time. */
type FormProblem =
  | { kind: "name" }
  | { kind: "json" }
  | { kind: "range" }
  | { kind: "api"; error: unknown };

function problemText(problem: FormProblem, t: Messages): string {
  switch (problem.kind) {
    case "name":
      return t.batch.nameRequired;
    case "json":
      return t.batch.invalidJson;
    case "range":
      return t.batch.arrayRange;
    case "api":
      return describeError(problem.error, t);
  }
}

/** The submission's transactions, or the reason they cannot be sent. */
function parseTransactions(text: string): TransactionItemInput[] | FormProblem {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { kind: "json" };
  }
  if (!Array.isArray(parsed) || parsed.length === 0 || parsed.length > MAX_TRANSACTIONS) {
    return { kind: "range" };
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

/**
 * Transaction batch screening: submit a batch of payments, list the user's evaluations (and the
 * demo samples), and read one evaluation's risk score and flagged transactions.
 */
export function BatchAnomalyPanel() {
  const { authorizedRequest } = useAuth();
  const { t } = useI18n();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [batches, setBatches] = useState<TransactionBatchEvaluationSummaryResponse[] | null>(
    null,
  );
  // Caught errors, worded at render time so they follow a language switch.
  const [listError, setListError] = useState<{ error: unknown } | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, TransactionBatchEvaluationResponse>>({});
  const [detailError, setDetailError] = useState<{ error: unknown } | null>(null);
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
          setListError({ error });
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
          setDetailError({ error });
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
    setDrawerOpen(false);
  }

  return (
    <>
      <MasterDetail
        title={t.batch.title}
        description={t.batch.description}
        rail={
          <>
            <div className="border-b border-rule p-3">
              <Button
                variant="primary"
                block
                onClick={() => {
                  setDrawerOpen(true);
                }}
              >
                {t.navigation.newBatch}
              </Button>
            </div>
            <BatchList
              batches={batches}
              error={listError === null ? null : describeError(listError.error, t)}
              selectedId={selectedId}
              onSelect={select}
            />
          </>
        }
      >
        {selectedId === null ? (
          <Inset className="text-ui text-ink-2">{t.batch.selectPrompt}</Inset>
        ) : shown !== null ? (
          <BatchDetail key={shown.id} evaluation={shown} stalled={active && polls >= MAX_POLLS} />
        ) : detailError !== null ? (
          <p role="alert" className="font-medium text-error">
            {describeError(detailError.error, t)}
          </p>
        ) : (
          <p className="text-ink-2">{t.batch.loadingBatch}</p>
        )}
      </MasterDetail>

      <SlideOver
        open={drawerOpen}
        title={t.batch.formHeading}
        closeLabel={t.navigation.closeDialog}
        onClose={() => {
          setDrawerOpen(false);
        }}
      >
        <BatchForm onEvaluated={handleEvaluated} />
      </SlideOver>
    </>
  );
}

function BatchForm({
  onEvaluated,
}: {
  onEvaluated: (evaluation: TransactionBatchEvaluationResponse) => void;
}) {
  const { authorizedRequest } = useAuth();
  const { t, locale } = useI18n();
  const headingId = useId();
  const nameId = useId();
  const transactionsId = useId();
  const transactionsHintId = useId();
  const currencyId = useId();
  const backgroundId = useId();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState<string>("USD");
  const [transactions, setTransactions] = useState("");
  // Queued by default: a synchronous evaluation can outlast the browser's wait in an outage.
  const [background, setBackground] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<FormProblem | null>(null);
  const [notice, setNotice] = useState<{ queued: boolean; name: string } | null>(null);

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
    setNotice(null);
    if (name.trim() === "") {
      setError({ kind: "name" });
      return;
    }
    const parsed = parseTransactions(transactions);
    if (!Array.isArray(parsed)) {
      setError(parsed);
      return;
    }
    setError(null);
    setSubmitting(true);
    const request = {
      batch_name: name.trim(),
      currency,
      language: locale,
      sync: !background,
      transactions: parsed,
    };
    authorizedRequest((token) => createTransactionBatch(token, request)).then(
      (evaluation) => {
        setSubmitting(false);
        setNotice({ queued: evaluation.status !== "COMPLETED", name: evaluation.batch_name });
        onEvaluated(evaluation);
      },
      (failure: unknown) => {
        setSubmitting(false);
        setError({ kind: "api", error: failure });
      },
    );
  }

  return (
    <form aria-labelledby={headingId} onSubmit={submit} noValidate className="space-y-4 p-4">
      <h3 id={headingId} className="font-display text-h3 font-semibold">
        {t.batch.formHeading}
      </h3>
      <TextField
        id={nameId}
        label={t.batch.name}
        type="text"
        autoComplete="off"
        maxLength={255}
        value={name}
        onChange={setName}
      />
      <div>
        <label htmlFor={currencyId} className={FIELD_LABEL}>
          {t.batch.currency}
        </label>
        <select
          id={currencyId}
          value={currency}
          onChange={(event) => {
            setCurrency(event.target.value);
          }}
          className={FIELD}
        >
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {code}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={transactionsId} className={FIELD_LABEL}>
          {t.batch.transactions}
        </label>
        {/* JSON is code, so it is set in the monospace face. */}
        <textarea
          id={transactionsId}
          value={transactions}
          onChange={(event) => {
            setTransactions(event.target.value);
          }}
          aria-describedby={transactionsHintId}
          rows={8}
          spellCheck={false}
          className={cx(FIELD, "font-mono")}
        />
        <p id={transactionsHintId} className="mt-1 text-ui text-ink-2">
          {t.batch.transactionsHint}
        </p>
        <Button variant="secondary" size="sm" onClick={loadExample} className="mt-3">
          {t.batch.loadExample}
        </Button>
      </div>
      <div className="flex items-start gap-2">
        <input
          id={backgroundId}
          type="checkbox"
          checked={background}
          onChange={(event) => {
            setBackground(event.target.checked);
          }}
          className="mt-0.5 h-4 w-4 accent-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
        />
        <label htmlFor={backgroundId} className="text-ui">
          {t.batch.background}
          <span className="block text-ink-3">{t.batch.backgroundHint}</span>
        </label>
      </div>
      {error !== null && (
        <p role="alert" className="text-ui font-medium text-error">
          {problemText(error, t)}
        </p>
      )}
      {notice !== null && (
        <p role="status" className="text-ui font-medium">
          {notice.queued ? t.batch.queued(notice.name) : t.batch.evaluated(notice.name)}
        </p>
      )}
      <Button type="submit" variant="primary" block aria-disabled={submitting}>
        {submitting ? t.batch.evaluating : t.batch.evaluate}
      </Button>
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
  const { t, format } = useI18n();
  return (
    <nav aria-label={t.batch.listNav} className="pb-2">
      <h3 className={RAIL_HEADING}>{t.batch.listNav}</h3>
      {error !== null && (
        <p role="alert" className="px-4 pb-2 text-ui font-medium text-error">
          {error}
        </p>
      )}
      {error === null && batches === null && (
        <p className="px-4 pb-2 text-ui text-ink-2">{t.batch.loadingBatches}</p>
      )}
      {batches?.length === 0 && (
        <p className="px-4 pb-2 text-ui text-ink-2">{t.batch.noBatches}</p>
      )}
      {batches !== null && batches.length > 0 && (
        <ul>
          {batches.map((batch) => (
            <li key={batch.id}>
              <button
                type="button"
                aria-current={batch.id === selectedId ? "true" : undefined}
                onClick={() => {
                  onSelect(batch.id);
                }}
                className={RAIL_ITEM}
              >
                <span className="block text-ui font-medium [overflow-wrap:anywhere]">
                  <Breakable text={batch.batch_name} />
                </span>
                <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-label">
                  {batch.is_sample && <SampleBadge />}
                  {batch.status === "COMPLETED" ? (
                    <span className="text-ink-2">
                      {t.batch.tierRisk(t.batch.tier[batch.risk_tier])},{" "}
                      {t.labels.findings(batch.anomaly_count, format.count(batch.anomaly_count))}
                    </span>
                  ) : (
                    <StatusMark state={lifecycleOf(batch.status)} className="text-label">
                      {t.batch.status[batch.status]}
                    </StatusMark>
                  )}
                  <span className="text-ink-3">{format.localDate(batch.created_at)}</span>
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
  evaluation: rawEvaluation,
  stalled,
}: {
  evaluation: TransactionBatchEvaluationResponse;
  stalled: boolean;
}) {
  const headingId = useId();
  const findingsId = useId();
  const { t, format, locale } = useI18n();
  const evaluation = localizeBatchEvaluation(rawEvaluation, locale);
  const completed = evaluation.status === "COMPLETED";

  return (
    <section aria-labelledby={headingId} className="min-w-0">
      <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h3
            id={headingId}
            className="font-display text-h1 font-semibold [overflow-wrap:anywhere]"
          >
            <Breakable text={evaluation.batch_name} />
          </h3>
          <p className="mt-1 text-ui text-ink-2">
            {t.batch.subtitle(
              evaluation.total_transactions,
              format.count(evaluation.total_transactions),
              evaluation.currency,
              format.localDate(evaluation.created_at),
            )}
          </p>
        </div>
        {completed && (
          <ProvenanceTag>
            {evaluation.is_fallback
              ? t.batch.rulesEngine
              : t.batch.aiEnriched(evaluation.model_name)}
          </ProvenanceTag>
        )}
      </header>

      {ACTIVE_STATUSES.has(evaluation.status) && (
        <p role="status" className="mt-6 max-w-[60ch] text-prose">
          {evaluation.status === "QUEUED" ? t.batch.queuedStatus : t.batch.inProgress}{" "}
          {stalled ? t.batch.stalled : t.batch.willAppear}
        </p>
      )}

      {evaluation.status === "FAILED" && (
        <p role="alert" className="mt-6 max-w-[60ch] font-medium text-error">
          {evaluation.error_message ?? t.batch.failedFallback}
        </p>
      )}

      {completed && (
        <>
          <Panel id={SECTION_IDS.batchScore} as="div" className="mt-6 scroll-mt-20">
            {/* The score and its scale on the left; the exposure, the view's carried total, on
                the right; the supporting figures under the scale. */}
            <div className="grid gap-x-10 gap-y-6 md:grid-cols-[minmax(0,1fr)_auto]">
              <div className="min-w-0">
                <RiskScale score={evaluation.batch_risk_score} tier={evaluation.risk_tier} />
              </div>
              <dl className="md:row-span-2">
                <dt className="text-label text-ink-3">{t.batch.exposure}</dt>
                <dd className="mt-1">
                  <KeyFigure
                    value={format.currency(
                      evaluation.total_anomalous_exposure,
                      evaluation.currency,
                    )}
                  />
                </dd>
              </dl>
              {/* The volume takes the width it needs; the count moves below when both do not fit. */}
              <dl className="flex flex-wrap gap-x-8 gap-y-4">
                <div>
                  <dt className="text-label text-ink-3">{t.batch.volume}</dt>
                  <dd className="mt-1">
                    <KeyFigure
                      size="h2"
                      ruled={false}
                      value={format.currency(
                        evaluation.total_monetary_volume,
                        evaluation.currency,
                      )}
                    />
                  </dd>
                </div>
                <div>
                  <dt className="text-label text-ink-3">{t.batch.flaggedCount}</dt>
                  <dd className="mt-1 font-display text-h2 tabular-nums lining-nums">
                    {format.count(evaluation.anomaly_count)}
                  </dd>
                </div>
              </dl>
            </div>

            <div id={SECTION_IDS.batchNarrative} className="mt-6 scroll-mt-20 border-t border-rule pt-5">
              <p
                lang={batchTextLang(evaluation.summary_narrative, evaluation.language, locale)}
                className="max-w-[65ch] text-prose"
              >
                {evaluation.summary_narrative}
              </p>
              <p className="mt-3 max-w-[65ch] text-ui text-ink-3">
                {evaluation.is_fallback ? t.batch.fallbackNote : t.batch.modelNote}
                {t.batch.computedNote}
              </p>
            </div>
          </Panel>

          <Panel id={SECTION_IDS.batchFindings} as="div" className="mt-6 scroll-mt-20">
            <div className="flex items-center gap-2.5">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-rule bg-sunken text-pen">
                <SectionIcon name="findings" />
              </span>
              <h4 id={findingsId} className="font-display text-h2 font-semibold">
                {t.batch.flaggedHeading}
              </h4>
            </div>
            {evaluation.anomalies.length === 0 ? (
              <p className="mt-3 max-w-[65ch] text-prose text-ink-2">{t.batch.noneFlagged}</p>
            ) : (
              <ul
                aria-labelledby={findingsId}
                className="mt-4 divide-y divide-rule rounded-md border border-rule bg-sunken/25"
              >
                {evaluation.anomalies.map((finding) => (
                  <FindingItem
                    key={finding.id}
                    finding={finding}
                    currency={evaluation.currency}
                    language={evaluation.language}
                  />
                ))}
              </ul>
            )}
          </Panel>
        </>
      )}
    </section>
  );
}

/** The batch score on a ruled 0–100 scale whose bands are the four risk tiers. */
function RiskScale({ score, tier }: { score: number; tier: BatchRiskTier }) {
  const labelId = useId();
  const { t, locale } = useI18n();
  const position = Math.min(100, Math.max(0, score));
  const label = t.batch.tierRisk(t.batch.tier[tier]);
  const shownScore = formatScore(score, locale);

  return (
    <div className="min-w-0 max-w-xl">
      <p id={labelId} className="text-label text-ink-3">
        {t.batch.riskScore}
      </p>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-2">
        <span className="font-display text-figure tabular-nums lining-nums">
          {shownScore}
        </span>
        <span className="text-ui text-ink-3">{t.batch.outOf}</span>
        <JudgementChip rank={tierRank(tier)} className="self-center">
          {label}
        </JudgementChip>
      </p>
      <div
        role="meter"
        aria-labelledby={labelId}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={score}
        aria-valuetext={t.batch.scoreText(shownScore, label.toLowerCase())}
        className="relative mt-3 h-4 border border-rule-strong shadow-control"
      >
        <div aria-hidden="true" className="flex h-full">
          {TIER_BANDS.map((band) => (
            <div
              key={band.tier}
              className={cx("h-full border-r border-rule-strong last:border-r-0", band.tint)}
              style={{ width: `${String(band.to - band.from)}%` }}
            />
          ))}
        </div>
        {/* The pen stroke: where the score falls on the scale. */}
        <div
          aria-hidden="true"
          className="absolute -top-1.5 -bottom-1.5 w-1 -translate-x-1/2 bg-ink transition-[left] duration-500 ease-out motion-reduce:transition-none"
          style={{ left: `${String(position)}%` }}
        />
      </div>
      <div aria-hidden="true" className="relative mt-1 h-4 text-xs tabular-nums text-ink-3">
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
  language,
}: {
  finding: FlaggedTransactionAnomalyResponse;
  currency: string;
  language: ProseLanguage;
}) {
  const headingId = useId();
  const confidenceId = useId();
  const flagsId = useId();
  const { t, format, locale } = useI18n();
  const percent = confidencePercent(finding.confidence_score);

  return (
    <li aria-labelledby={headingId} className="p-4">
      <h5 id={headingId} className="text-prose font-semibold [overflow-wrap:anywhere]">
        {t.batch.row} <span className="tabular-nums">{finding.row_index}</span>{" "}
        <Identifier className="font-normal">
          <Breakable text={finding.transaction_id} />
        </Identifier>
      </h5>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui text-ink-2">
        <SeverityBadge severity={finding.severity} />
        <span>{t.batch.category[finding.anomaly_category]}</span>
        <span className="text-ink tabular-nums lining-nums">
          {format.currency(finding.amount, currency)}
        </span>
        <span className="[overflow-wrap:anywhere]">{finding.counterparty}</span>
      </p>
      <div className="mt-2 flex items-center gap-3 text-ui">
        <span id={confidenceId} className="text-ink-3">
          {t.batch.confidence}
        </span>
        <div
          role="meter"
          aria-labelledby={confidenceId}
          aria-valuemin={0}
          aria-valuemax={1}
          aria-valuenow={finding.confidence_score}
          aria-valuetext={percent}
          className="h-1.5 w-24 border border-rule bg-sunken"
        >
          <div className="h-full bg-ink-2" style={{ width: percent }} />
        </div>
        <span aria-hidden="true" className="text-ink-2 tabular-nums">
          {percent}
        </span>
      </div>
      <p
        lang={batchTextLang(finding.explanation, language, locale)}
        className="mt-2 max-w-[65ch] text-prose"
      >
        {finding.explanation}
      </p>
      <p id={flagsId} className="sr-only">
        {t.batch.auditFlags}
      </p>
      <ul aria-labelledby={flagsId} className="mt-2 flex flex-wrap gap-1.5">
        {finding.audit_flags.map((flag) => (
          <li
            key={flag}
            title={flag}
            data-flag={flag}
            className="rounded-xs border border-rule bg-sunken px-2 py-0.5 text-caption font-medium text-ink-2"
          >
            {localizeAuditFlag(flag, locale, t)}
          </li>
        ))}
      </ul>
    </li>
  );
}
