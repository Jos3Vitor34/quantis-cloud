import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { createDemoSession } from "../services/authApi";
import type { UserResponse } from "../types/auth";

/**
 * Tokens live in memory only: nothing sensitive is written to web storage, at the cost of
 * losing the session on reload. Refresh and persistence arrive with the refresh-rotation
 * story (T040-T047).
 */
export interface Session {
  user: UserResponse;
  accessToken: string;
  refreshToken: string;
}

interface AuthContextValue {
  session: Session | null;
  /** Rejects with `ApiError` when the demo session cannot be created. */
  startDemoSession: () => Promise<void>;
  endSession: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);

  const startDemoSession = useCallback(async () => {
    const tokens = await createDemoSession();
    setSession({
      user: tokens.user,
      accessToken: tokens.access_token,
      refreshToken: tokens.refresh_token,
    });
  }, []);

  const endSession = useCallback(() => {
    setSession(null);
  }, []);

  const value = useMemo(
    () => ({ session, startDemoSession, endSession }),
    [session, startDemoSession, endSession],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return value;
}
