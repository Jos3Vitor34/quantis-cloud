import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import type { ErrorCode, TokenResponse } from "../src/types/auth";
import { TEST_API, jsonResponse, renderAppInPortuguese, routeWorkspace } from "./i18nTestUtils";
import type { Route } from "./i18nTestUtils";

const EMAIL = "analyst@example.com";
const PASSWORD = "Passw0rd1";
const LOGIN = `POST ${TEST_API("/auth/login")}`;
const LOGOUT = `POST ${TEST_API("/auth/logout")}`;
const REFRESH = `POST ${TEST_API("/auth/refresh")}`;
const CHANGE = `POST ${TEST_API("/auth/change-password")}`;
const LOGOUT_ALL = `POST ${TEST_API("/auth/logout-all")}`;
const AUDITS = `GET ${TEST_API("/audits")}`;
const BATCHES = `GET ${TEST_API("/batches")}`;

const REVOKED =
  "Your session was ended. This usually happens when the password is changed, or every device is signed out, from another device. If that wasn’t you, sign in and change your password.";
const ENDED = "Your session has ended. Sign in again.";
const DEMO_ENDED =
  "Your demo session has ended. Start another one to keep exploring; it begins again with the sample data.";

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function standardSession(): TokenResponse {
  return {
    access_token: "access",
    refresh_token: "refresh",
    token_type: "bearer",
    expires_in: 900,
    user: {
      id: "a1b2c3d4-0b0e-4a43-9c53-8a5d3a3b8f22",
      email: EMAIL,
      is_demo: false,
      created_at: "2026-10-29T12:00:00Z",
      updated_at: "2026-10-29T12:00:00Z",
    },
  };
}

const signedIn: Route = () => jsonResponse(standardSession());
const refused =
  (errorCode: ErrorCode): Route =>
  () =>
    jsonResponse({ detail: "The server's own words.", error_code: errorCode }, { status: 401 });

function renderApp(): void {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
}

/** Signs in through the modal, open already or not. */
async function signIn(): Promise<void> {
  if (screen.queryByRole("dialog") === null) {
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  }
  const dialog = within(screen.getByRole("dialog"));
  await userEvent.type(dialog.getByLabelText("Email"), EMAIL);
  await userEvent.type(dialog.getByLabelText("Password"), PASSWORD);
  await userEvent.click(dialog.getByRole("button", { name: "Sign in" }));
}

/** The notice of the sign-in form the workspace fell back to. */
async function notice(): Promise<HTMLElement> {
  return within(await screen.findByRole("dialog", { name: "Sign in to your account" })).findByRole(
    "alert",
  );
}

describe("why the session ended", () => {
  it.each<[string, Record<string, Route>, string]>([
    [
      "another device revoked it",
      { [AUDITS]: refused("AUTH_TOKEN_REVOKED") },
      REVOKED,
    ],
    [
      "another device revoked it while the access token was out of date",
      { [AUDITS]: refused("AUTH_TOKEN_EXPIRED"), [REFRESH]: refused("AUTH_TOKEN_REVOKED") },
      REVOKED,
    ],
    [
      "it reached its time limit",
      { [AUDITS]: refused("AUTH_TOKEN_EXPIRED"), [REFRESH]: refused("AUTH_TOKEN_EXPIRED") },
      ENDED,
    ],
  ])("says so on the sign-in form when %s", async (_name, routes, text) => {
    routeWorkspace(fetchMock, { [LOGIN]: signedIn, ...routes });
    renderApp();

    await signIn();

    expect(await notice()).toHaveTextContent(text);
  });

  it("points to the new password when the change before it got no answer", async () => {
    let attempts = 0;
    routeWorkspace(fetchMock, {
      [LOGIN]: signedIn,
      [CHANGE]: (init, url) => {
        attempts += 1;
        return attempts === 1
          ? Promise.reject(new TypeError("Failed to fetch"))
          : refused("AUTH_TOKEN_REVOKED")(init, url);
      },
    });
    renderApp();
    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: "Account security" }));
    await userEvent.type(screen.getByLabelText("Current password"), PASSWORD);
    await userEvent.type(screen.getByLabelText("New password"), "N3wPassword");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "N3wPassword");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    await screen.findByRole("alert");

    await userEvent.click(screen.getByRole("button", { name: "Change password" }));

    expect(await notice()).toHaveTextContent(
      "Your session ended after a password change that could not be confirmed. Sign in with the new password; if it doesn’t work, use the old one.",
    );
  });

  it("is said even when the user was signing out of every device at that moment", async () => {
    routeWorkspace(fetchMock, { [LOGIN]: signedIn, [LOGOUT_ALL]: refused("AUTH_TOKEN_REVOKED") });
    renderApp();
    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: "Account security" }));

    await userEvent.click(screen.getByRole("button", { name: "Sign out of all devices" }));

    expect(await notice()).toHaveTextContent(REVOKED);
  });

  // The server revokes this device's tokens too, so a request can be refused before the answer.
  it("does not blame another device for the user's own sign-out of every device", async () => {
    let answer: (response: Response) => void = () => undefined;
    routeWorkspace(fetchMock, {
      [LOGIN]: signedIn,
      [BATCHES]: refused("AUTH_TOKEN_REVOKED"),
      [LOGOUT_ALL]: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    });
    renderApp();
    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: "Account security" }));
    await userEvent.click(screen.getByRole("button", { name: "Sign out of all devices" }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));

    await userEvent.click(screen.getByRole("tab", { name: "Transaction batches" }));

    expect(await screen.findByRole("button", { name: /explore 1-click demo/i })).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    answer(jsonResponse({ message: "All sessions terminated successfully." }));
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
    expect(screen.getByRole("dialog", { name: "Sign in to your account" })).toBeVisible();
  });

  it("is forgotten once the user signs in again, and never follows a sign-out of theirs", async () => {
    let listed = 0;
    routeWorkspace(fetchMock, {
      [LOGIN]: signedIn,
      [LOGOUT]: () => jsonResponse({ message: "Session terminated successfully." }),
      [AUDITS]: (init, url) => {
        listed += 1;
        return listed === 1
          ? refused("AUTH_TOKEN_REVOKED")(init, url)
          : jsonResponse({ items: [], total: 0 });
      },
    });
    renderApp();
    await signIn();
    await notice();

    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sign in" }));

    expect(screen.getByRole("dialog", { name: "Sign in to your account" })).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  // A visitor has no password, so the sign-in form would be a dead end.
  it.each<[string, Record<string, Route>]>([
    ["its hour is over", { [AUDITS]: refused("AUTH_DEMO_SESSION_EXPIRED") }],
    [
      "its account has been deleted since",
      { [AUDITS]: refused("AUTH_TOKEN_EXPIRED"), [REFRESH]: refused("AUTH_TOKEN_INVALID") },
    ],
  ])("invites a demo visitor to start again when %s, without the form", async (_name, routes) => {
    routeWorkspace(fetchMock, routes);
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(DEMO_ENDED);
    expect(screen.getByRole("button", { name: /explore 1-click demo/i })).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // Whoever opens the form from there is not signing back in to the demo.
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(within(screen.getByRole("dialog")).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("is forgotten once the visitor starts another demo and leaves it", async () => {
    let listed = 0;
    routeWorkspace(fetchMock, {
      [LOGOUT]: () => jsonResponse({ message: "Session terminated successfully." }),
      [AUDITS]: (init, url) => {
        listed += 1;
        return listed === 1
          ? refused("AUTH_DEMO_SESSION_EXPIRED")(init, url)
          : jsonResponse({ items: [], total: 0 });
      },
    });
    renderApp();
    await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));
    await screen.findByRole("alert");

    await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));
    await userEvent.click(await screen.findByRole("button", { name: "End demo session" }));

    expect(await screen.findByRole("button", { name: /explore 1-click demo/i })).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("invites a demo visitor to start again in Portuguese too", async () => {
    routeWorkspace(fetchMock, { [AUDITS]: refused("AUTH_DEMO_SESSION_EXPIRED") });
    renderAppInPortuguese();

    await userEvent.click(screen.getByRole("button", { name: /explorar demonstração/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sua sessão de demonstração terminou. Inicie outra para continuar explorando; ela recomeça com os dados de exemplo.",
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("is said in Portuguese too", async () => {
    routeWorkspace(fetchMock, { [LOGIN]: signedIn, [AUDITS]: refused("AUTH_TOKEN_REVOKED") });
    renderAppInPortuguese();
    await userEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await userEvent.type(screen.getByLabelText("E-mail"), EMAIL);
    await userEvent.type(screen.getByLabelText("Senha"), PASSWORD);

    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Entrar" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sua sessão foi encerrada. Isso costuma acontecer quando a senha é alterada, ou todos os dispositivos são desconectados, a partir de outro dispositivo. Se não foi você, entre e altere a sua senha.",
    );
  });
});
