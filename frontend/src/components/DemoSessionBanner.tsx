import { useEffect, useState } from "react";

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

  return (
    <div role="status" className="border-b border-ink/25 bg-flag px-4 py-2 text-sm text-ink">
      <p className="mx-auto max-w-5xl">
        <span className="font-semibold">Evaluation mode.</span>{" "}
        {minutes > 0 ? (
          <>
            This demo session ends 1 hour after it started.{" "}
            <span className="font-medium tabular-nums">
              {minutes} {minutes === 1 ? "minute" : "minutes"} remaining.
            </span>
          </>
        ) : (
          "This demo session has ended. Start a new one from the login page."
        )}
      </p>
    </div>
  );
}
