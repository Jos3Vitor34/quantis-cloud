import { useCallback, useState } from "react";

import { useAuth } from "../context/AuthContext";
import type { ChangePasswordRequest } from "../types/auth";

export type PasswordChangeOutcome = { changed: true } | { changed: false; error: unknown };

export interface PasswordChange {
  pending: boolean;
  /** How the last attempt ended; null before one, while one runs and once dismissed. */
  outcome: PasswordChangeOutcome | null;
  /** Resolves with the outcome, whatever it is; never rejects. */
  submit: (change: ChangePasswordRequest) => Promise<PasswordChangeOutcome>;
  dismiss: () => void;
}

/**
 * A password change that outlives the panel it was started from: hold it in the page, so closing
 * the panel does not lose how the change ended.
 */
export function usePasswordChange(): PasswordChange {
  const { changePassword } = useAuth();
  const [pending, setPending] = useState(false);
  const [outcome, setOutcome] = useState<PasswordChangeOutcome | null>(null);

  const submit = useCallback(
    async (change: ChangePasswordRequest) => {
      setOutcome(null);
      setPending(true);
      const result = await changePassword(change).then(
        (): PasswordChangeOutcome => ({ changed: true }),
        (error: unknown): PasswordChangeOutcome => ({ changed: false, error }),
      );
      setOutcome(result);
      setPending(false);
      return result;
    },
    [changePassword],
  );

  const dismiss = useCallback(() => {
    setOutcome(null);
  }, []);

  return { pending, outcome, submit, dismiss };
}
