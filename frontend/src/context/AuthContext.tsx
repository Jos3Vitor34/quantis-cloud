import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { createDemoSession, loginUser } from "../services/authApi";
import type { UserLoginRequest, UserResponse } from "../types/auth";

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
  /** Rejects with `ApiError` when the credentials are refused or the server is unreachable. */
  signIn: (credentials: UserLoginRequest) => Promise<void>;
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

  const signIn = useCallback(async (credentials: UserLoginRequest) => {
    const tokens = await loginUser(credentials);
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
    () => ({ session, startDemoSession, signIn, endSession }),
    [session, startDemoSession, signIn, endSession],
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
