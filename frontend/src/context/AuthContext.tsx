import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import {
  ApiError,
  createDemoSession,
  loginUser,
  logoutSession,
  refreshSession,
} from "../services/authApi";
import type { TokenResponse, UserLoginRequest, UserResponse } from "../types/auth";

/**
 * Tokens live in memory only: nothing sensitive is written to web storage, at the cost of
 * losing the session on reload.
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
  /**
   * Runs `call` with the current access token. When the server answers 401 the session is
   * renewed once and `call` is retried with the new token; if the renewal is refused the
   * session ends. Rejects with `ApiError`.
   */
  authorizedRequest: <T>(call: (accessToken: string) => Promise<T>) => Promise<T>;
  /**
   * Revokes the refresh token on the server, then ends the session locally. The session ends
   * even when the server cannot be reached.
   */
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function toSession(tokens: TokenResponse): Session {
  return {
    user: tokens.user,
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
  };
}

function sessionEnded(): ApiError {
  return new ApiError(
    401,
    "Your session has ended. Sign in again.",
    "AUTH_TOKEN_INVALID",
    null,
    "session_ended",
  );
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  // Mirrors `session` so async callbacks see the newest tokens, not those of the render that
  // created them.
  const sessionRef = useRef<Session | null>(null);
  const renewal = useRef<Promise<Session> | null>(null);
  const signOutInFlight = useRef<Promise<void> | null>(null);

  const replaceSession = useCallback((next: Session | null) => {
    sessionRef.current = next;
    setSession(next);
  }, []);

  const startDemoSession = useCallback(async () => {
    replaceSession(toSession(await createDemoSession()));
  }, [replaceSession]);

  const signIn = useCallback(
    async (credentials: UserLoginRequest) => {
      replaceSession(toSession(await loginUser(credentials)));
    },
    [replaceSession],
  );

  const performRenewal = useCallback(async (): Promise<Session> => {
    const current = sessionRef.current;
    if (current === null) {
      throw sessionEnded();
    }
    try {
      const renewed = toSession(await refreshSession(current.refreshToken));
      replaceSession(renewed);
      return renewed;
    } catch (caught) {
      // Only a refusal ends the session; an unreachable server may recover, and the same
      // refresh token is still usable then.
      if (caught instanceof ApiError && caught.status === 401) {
        replaceSession(null);
      }
      throw caught;
    }
  }, [replaceSession]);

  /** Refresh tokens work once, so concurrent callers must share a single renewal. */
  const renewSession = useCallback((): Promise<Session> => {
    const existing = renewal.current;
    if (existing !== null) {
      return existing;
    }
    const attempt = performRenewal().finally(() => {
      renewal.current = null;
    });
    renewal.current = attempt;
    return attempt;
  }, [performRenewal]);

  const authorizedRequest = useCallback(
    async function authorizedRequest<T>(call: (accessToken: string) => Promise<T>): Promise<T> {
      const used = sessionRef.current;
      if (used === null) {
        throw sessionEnded();
      }
      try {
        return await call(used.accessToken);
      } catch (caught) {
        if (!(caught instanceof ApiError) || caught.status !== 401) {
          throw caught;
        }
        if (caught.errorCode === "AUTH_DEMO_SESSION_EXPIRED") {
          // The hour is over; there is nothing to renew.
          replaceSession(null);
          throw caught;
        }
        const latest = sessionRef.current;
        if (latest === null) {
          throw caught;
        }
        // A request that failed together with this one may already have renewed the session.
        const renewed = latest.accessToken === used.accessToken ? await renewSession() : latest;
        return call(renewed.accessToken);
      }
    },
    [renewSession, replaceSession],
  );

  const signOut = useCallback((): Promise<void> => {
    const existing = signOutInFlight.current;
    if (existing !== null) {
      return existing;
    }
    const attempt = (async () => {
      try {
        // A renewal replaces the refresh token; revoke the live one, not the spent one.
        const pendingRenewal = renewal.current;
        if (pendingRenewal !== null) {
          await pendingRenewal.catch(() => undefined);
        }
        const current = sessionRef.current;
        if (current !== null) {
          await logoutSession(current.refreshToken);
        }
      } catch {
        // The user asked to leave, so an unreachable server or an already-revoked token must
        // not keep them signed in. The tokens only ever lived in memory and are dropped below.
      }
      replaceSession(null);
    })().finally(() => {
      signOutInFlight.current = null;
    });
    signOutInFlight.current = attempt;
    return attempt;
  }, [replaceSession]);

  const value = useMemo(
    () => ({ session, startDemoSession, signIn, authorizedRequest, signOut }),
    [session, startDemoSession, signIn, authorizedRequest, signOut],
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
