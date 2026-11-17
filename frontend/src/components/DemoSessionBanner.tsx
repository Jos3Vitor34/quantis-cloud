import { useEffect, useState } from "react";

import { PAGE_WIDTH } from "./ui/layout";

const DEMO_SESSION_MS = 60 * 60 * 1000;
const MINUTE_MS = 60 * 1000;
const TICK_MS = 30 * 1000;

function minutesRemaining(startedAt: string, now: number): number {
  return Math.max(0, Math.ceil((Date.parse(startedAt) + DEMO_SESSION_MS - now) / MINUTE_MS));
}

/** Evaluation-mode notice for demo users. `startedAt` is the demo user's `created_at`. */
export function DemoSessionBanner({ startedAt }: { startedAt: string }) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = setInterval(() => {
      setNow(Date.now());
    }, TICK_MS);
    return () => {
      clearInterval(timer);
    };
  }, []);

  const minutes = minutesRemaining(startedAt, now);

  // role="status" is a polite live region, so it holds only the notice that changes once
  // (when the session ends). The per-minute countdown is a role="timer", which is not announced.
  return (
    <div className="border-b border-rule-strong bg-flag px-4 py-2 text-ui text-ink sm:px-6">
      <p className={PAGE_WIDTH}>
        <span role="status">
          <span className="font-semibold">Evaluation mode.</span>{" "}
          {minutes > 0
            ? "This demo session ends 1 hour after it started."
            : "This demo session has ended. Start a new one from the login page."}
        </span>
        {minutes > 0 && (
          <>
            {" "}
            <span role="timer" className="font-medium tabular-nums">
              {minutes} {minutes === 1 ? "minute" : "minutes"} remaining.
            </span>
          </>
        )}
      </p>
    </div>
  );
}
