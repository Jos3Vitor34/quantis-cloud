import { useState } from "react";
import { Navigate } from "react-router-dom";

import { useAuth } from "../context/AuthContext";
import { ApiError } from "../services/authApi";

const GENERIC_ERROR = "Something went wrong. Please try again.";
// The API's rate-limit message ends with this; a concrete wait time replaces it.
const GENERIC_RETRY_SUFFIX = /\s*Try again later\.?\s*$/i;

function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return GENERIC_ERROR;
  }
  if (error.status === 429 && error.retryAfterSeconds !== null) {
    const minutes = Math.max(1, Math.ceil(error.retryAfterSeconds / 60));
    const message = error.message.replace(GENERIC_RETRY_SUFFIX, "");
    return `${message} Try again in about ${String(minutes)} ${minutes === 1 ? "minute" : "minutes"}.`;
  }
  return error.message;
}

const LEDGER_ROWS = [
  { entry: "4411", vendor: "Northwind Supplies", amount: "12,480.00", flagged: false },
  { entry: "4412", vendor: "Harbor Freight Co.", amount: "3,206.50", flagged: false },
  { entry: "4413", vendor: "Northwind Supplies", amount: "12,480.00", flagged: true },
  { entry: "4414", vendor: "Alder & Finch LLP", amount: "9,750.00", flagged: false },
];

/** A static sample of what an audit surfaces: one entry that repeats an earlier one. */
function LedgerPreview() {
  return (
    <div
      role="img"
      aria-label="Sample ledger in which entry 4413 is flagged as a possible duplicate of entry 4411"
      className="border border-rule bg-white/60 text-sm tabular-nums"
    >
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-ink/40 text-left font-medium">
            <th className="px-4 py-2 font-medium">Entry</th>
            <th className="px-4 py-2 font-medium">Vendor</th>
            <th className="px-4 py-2 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {LEDGER_ROWS.map((row) => (
            <tr
              key={row.entry}
              className={row.flagged ? "bg-flag" : "border-b border-rule last:border-b-0"}
            >
              <td className="px-4 py-2">{row.entry}</td>
              <td className="px-4 py-2">{row.vendor}</td>
              <td className="px-4 py-2 text-right">{row.amount}</td>
            </tr>
          ))}
          <tr className="bg-flag text-xs">
            <td colSpan={3} className="px-4 pb-2 font-medium">
              Possible duplicate of entry 4411
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export function LoginPage() {
  const { session, startDemoSession } = useAuth();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (session !== null) {
    return <Navigate to="/workspace" replace />;
  }

  async function handleStartDemo() {
    if (pending) {
      return;
    }
    setPending(true);
    setError(null);
    try {
      await startDemoSession();
    } catch (caught) {
      setError(describeError(caught));
      setPending(false);
    }
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6 md:py-16">
      <p className="font-display text-xl font-semibold">Quantis Cloud</p>
      <div className="mt-12 grid gap-12 md:mt-20 md:grid-cols-[1.1fr_1fr] md:items-center">
        <section>
          <h1 className="font-display text-4xl leading-tight font-semibold text-balance md:text-5xl">
            Find the entry that doesn&rsquo;t add up.
          </h1>
          <p className="mt-5 max-w-[60ch] text-lg leading-relaxed">
            Quantis Cloud checks spreadsheets for duplicates, outliers and other anomalies. Open a
            prefilled workspace with one click. No account needed, and the session ends after 1
            hour.
          </p>
          <button
            type="button"
            onClick={() => {
              void handleStartDemo();
            }}
            // aria-disabled instead of `disabled` keeps keyboard focus on the button.
            aria-disabled={pending}
            aria-busy={pending}
            className="mt-8 rounded-md bg-pen px-6 py-3 text-base font-medium text-white hover:bg-pen-deep focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70"
          >
            {pending ? "Starting demo…" : "Start the 1-click recruiter demo"}
          </button>
          {error !== null && (
            <p role="alert" className="mt-4 max-w-[60ch] font-medium text-error">
              {error}
            </p>
          )}
        </section>
        <LedgerPreview />
      </div>
    </main>
  );
}
