import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import {
  ApiError,
  changePassword as changePasswordRequest,
  createDemoSession,
  loginUser,
  logoutAllSessions,
  logoutSession,
  refreshSession,
} from "../services/authApi";
import type {
  ChangePasswordRequest,
  TokenResponse,
  UserLoginRequest,
  UserResponse,
} from "../types/auth";

/**
 * Tokens live in memory only: nothing sensitive is written to web storage, at the cost of
 * losing the session on reload.
 */
export interface Session {
  user: UserResponse;
  accessToken: string;
  refreshToken: string;
}

/**
 * Why the server ended a session the user had not left: its tokens were revoked, it could not be
 * renewed any more, a password change that got no answer seems to have worked, or it was a demo.
 */
export type SessionEnd = "revoked" | "ended" | "password_unconfirmed" | "demo_ended";

interface AuthContextValue {
  session: Session | null;
  /** Null while signed in and after a sign-out the user asked for. */
  sessionEnd: SessionEnd | null;
  /** Rejects with `ApiError` when the demo session cannot be created. */
  startDemoSession: () => Promise<void>;
  /** Rejects with `ApiError` when the credentials are refused or the server is unreachable. */
  signIn: (credentials: UserLoginRequest) => Promise<void>;
  /**
   * Runs `call` with the current access token. When the server answers 401 the session is
   * renewed once and `call` is retried with the new token; if the renewal is refused, or the
   * session was revoked, the session ends. Rejects with `ApiError`.
   */
  authorizedRequest: <T>(call: (accessToken: string) => Promise<T>) => Promise<T>;
  /**
   * Revokes the refresh token on the server, then ends the session locally. The session ends
   * even when the server cannot be reached.
   */
  signOut: () => Promise<void>;
  /**
   * Ends every session of the account on the server, then this one. Rejects with `ApiError`
   * and keeps the session when the server did not do it: the other devices are still signed in.
   */
  signOutAll: () => Promise<void>;
  /**
   * Changes the password, which signs out every other device, and carries on with the new
   * tokens. Rejects with `ApiError`; a wrong current password (403) keeps the session.
   */
  changePassword: (change: ChangePasswordRequest) => Promise<void>;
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

/** Resolves once `action` has ended, however it ended. */
async function settled(action: Promise<unknown> | null): Promise<void> {
  await action?.catch(() => undefined);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [sessionEnd, setSessionEnd] = useState<SessionEnd | null>(null);
  // Mirrors `session` so async callbacks see the newest tokens, not those of the render that
  // created them.
  const sessionRef = useRef<Session | null>(null);
  const renewal = useRef<Promise<Session> | null>(null);
  const passwordChange = useRef<Promise<void> | null>(null);
  const signOutInFlight = useRef<Promise<void> | null>(null);
  // True from a password change that got no answer until the tokens are replaced.
  const changeUnconfirmed = useRef(false);

  const replaceSession = useCallback((next: Session | null, end: SessionEnd | null = null) => {
    sessionRef.current = next;
    changeUnconfirmed.current = false;
    setSession(next);
    setSessionEnd(end);
  }, []);

  /** Ends the session because the server refused it, and keeps the reason for the landing page. */
  const endRefusedSession = useCallback(
    (refusal: ApiError) => {
      const current = sessionRef.current;
      if (current === null) {
        return; // a request that failed together with this one has already ended it
      }
      if (current.user.is_demo) {
        replaceSession(null, "demo_ended");
      } else if (changeUnconfirmed.current) {
        replaceSession(null, "password_unconfirmed");
      } else {
        replaceSession(null, refusal.errorCode === "AUTH_TOKEN_REVOKED" ? "revoked" : "ended");
      }
    },
    [replaceSession],
  );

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
        endRefusedSession(caught);
      }
      throw caught;
    }
  }, [endRefusedSession, replaceSession]);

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

  const requestWithSession = useCallback(
    async function requestWithSession<T>(
      call: (accessToken: string) => Promise<T>,
      beforeJudging: () => Promise<void>,
    ): Promise<T> {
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
          endRefusedSession(caught);
          throw caught;
        }
        await beforeJudging();
        const latest = sessionRef.current;
        if (latest === null) {
          throw caught;
        }
        // A request that failed together with this one may already have renewed the session.
        if (latest.accessToken !== used.accessToken) {
          return call(latest.accessToken);
        }
        if (caught.errorCode === "AUTH_TOKEN_REVOKED") {
          // The refresh token was revoked with it, so a renewal could only be refused.
          endRefusedSession(caught);
          throw caught;
        }
        const renewed = await renewSession();
        return call(renewed.accessToken);
      }
    },
    [endRefusedSession, renewSession],
  );

  const authorizedRequest = useCallback(
    <T,>(call: (accessToken: string) => Promise<T>): Promise<T> =>
      // A password change revokes the old tokens before its answer brings the new ones, so a
      // refusal in between says nothing about this session yet.
      requestWithSession(call, () => settled(passwordChange.current)),
    [requestWithSession],
  );

  /** Waits for whatever is replacing the tokens, so its answer cannot undo what comes next. */
  const tokensSettled = useCallback(async () => {
    await settled(passwordChange.current);
    await settled(renewal.current);
  }, []);

  const changePassword = useCallback(
    async (change: ChangePasswordRequest) => {
      await tokensSettled();
      const attempt = (async () => {
        try {
          const tokens = await requestWithSession(
            (accessToken) => changePasswordRequest(accessToken, change),
            () => Promise.resolve(),
          );
          replaceSession(toSession(tokens));
        } catch (caught) {
          // Noted before `attempt` settles: a refused request may be waiting for it to be judged.
          if (caught instanceof ApiError && caught.kind === "password_change_unconfirmed") {
            changeUnconfirmed.current = true;
          }
          throw caught;
        }
      })().finally(() => {
        passwordChange.current = null;
      });
      passwordChange.current = attempt;
      await attempt;
    },
    [replaceSession, requestWithSession, tokensSettled],
  );

  const signOutAll = useCallback(async () => {
    await tokensSettled();
    await authorizedRequest(logoutAllSessions);
    replaceSession(null);
  }, [authorizedRequest, replaceSession, tokensSettled]);

  const signOut = useCallback((): Promise<void> => {
    const existing = signOutInFlight.current;
    if (existing !== null) {
      return existing;
    }
    const attempt = (async () => {
      try {
        // A renewal or a password change replaces the refresh token; revoke the live one, not
        // the spent one.
        await tokensSettled();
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
  }, [replaceSession, tokensSettled]);

  const value = useMemo(
    () => ({
      session,
      sessionEnd,
      startDemoSession,
      signIn,
      authorizedRequest,
      signOut,
      signOutAll,
      changePassword,
    }),
    [
      session,
      sessionEnd,
      startDemoSession,
      signIn,
      authorizedRequest,
      signOut,
      signOutAll,
      changePassword,
    ],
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
