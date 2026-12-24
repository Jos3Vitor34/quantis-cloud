import { useCallback, useState } from "react";

export type AttemptOutcome = { done: true } | { done: false; error: unknown };

export interface Attempt<Input extends unknown[]> {
  pending: boolean;
  /** How the last attempt ended; null before one, while one runs and once dismissed. */
  outcome: AttemptOutcome | null;
  /** Resolves with the outcome, whatever it is; never rejects. */
  submit: (...input: Input) => Promise<AttemptOutcome>;
  dismiss: () => void;
}

/**
 * An action that outlives the panel it was started from: hold it in the page, so closing the panel
 * does not lose how the action ended.
 */
export function useAttempt<Input extends unknown[]>(
  action: (...input: Input) => Promise<void>,
): Attempt<Input> {
  const [pending, setPending] = useState(false);
  const [outcome, setOutcome] = useState<AttemptOutcome | null>(null);

  const submit = useCallback(
    async (...input: Input) => {
      setOutcome(null);
      setPending(true);
      const result = await action(...input).then(
        (): AttemptOutcome => ({ done: true }),
        (error: unknown): AttemptOutcome => ({ done: false, error }),
      );
      setOutcome(result);
      setPending(false);
      return result;
    },
    [action],
  );

  const dismiss = useCallback(() => {
    setOutcome(null);
  }, []);

  return { pending, outcome, submit, dismiss };
}
