import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import { AuthProvider, useAuth } from "../src/context/AuthContext";
import { getCurrentUser } from "../src/services/authApi";
import { describeError } from "../src/services/describeError";
import { API_BASE_URL } from "../src/types/auth";
import type {
  ErrorResponse,
  MessageResponse,
  TokenResponse,
  UserResponse,
} from "../src/types/auth";

const DEMO_URL = `${API_BASE_URL}/api/v1/auth/demo`;
const DEMO_BUTTON = /explore 1-click demo/i;

function demoSession(createdAt: Date = new Date()): TokenResponse {
  const timestamp = createdAt.toISOString();
  return {
    access_token: "access-token-value",
    refresh_token: "refresh-token-value",
    token_type: "bearer",
    expires_in: 900,
    user: {
      id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
      email: "demo-5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11@demo.quantis.local",
      is_demo: true,
      created_at: timestamp,
      updated_at: timestamp,
    },
  };
}

function jsonResponse(
  body: TokenResponse | UserResponse | ErrorResponse | MessageResponse,
  init: ResponseInit = {},
): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

/** Calls to the auth API; the workspace also lists audits and batches as soon as it opens. */
function authCalls(fetchMock: ReturnType<typeof vi.fn<typeof fetch>>): unknown[] {
  return fetchMock.mock.calls.filter(
    ([target]) =>
      typeof target !== "string" ||
      !(target.includes("/api/v1/audits") || target.includes("/api/v1/batches")),
  );
}

function renderApp(path = "/"): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("1-click recruiter demo flow", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("offers a prominent 1-click recruiter demo button on the login page", () => {
    renderApp();

    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeEnabled();
  });

  it("creates a demo session with an unauthenticated POST to /api/v1/auth/demo", async () => {
    fetchMock.mockResolvedValue(jsonResponse(demoSession()));
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    await waitFor(() => {
      expect(authCalls(fetchMock)).toHaveLength(1);
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(DEMO_URL);
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).has("Authorization")).toBe(false);
  });

  it("redirects to the sample audit workspace with an evaluation-mode banner", async () => {
    fetchMock.mockResolvedValue(jsonResponse(demoSession()));
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    expect(
      await screen.findByRole("heading", { name: /sample audit workspace/i }),
    ).toBeVisible();
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent(/evaluation mode/i);
    expect(banner).toHaveTextContent(/time limit/i);
    expect(screen.queryByRole("button", { name: DEMO_BUTTON })).not.toBeInTheDocument();
  });

  it("shows how much of the one-hour demo session is left", async () => {
    const startedTwentyMinutesAgo = new Date(Date.now() - 20 * 60 * 1000);
    fetchMock.mockResolvedValue(jsonResponse(demoSession(startedTwentyMinutesAgo)));
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    expect(await screen.findByRole("timer")).toHaveTextContent(/40 minutes remaining/i);
  });

  it("keeps focus on the button and ignores repeat clicks while the session is created", async () => {
    let resolveRequest: (response: Response) => void = () => undefined;
    fetchMock.mockReturnValue(
      new Promise<Response>((resolve) => {
        resolveRequest = resolve;
      }),
    );
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    // aria-disabled, not `disabled`: a disabled button drops keyboard focus to <body>.
    const pendingButton = screen.getByRole("button", { name: /starting/i });
    expect(pendingButton).toHaveAttribute("aria-disabled", "true");
    expect(pendingButton).not.toHaveAttribute("disabled");
    expect(pendingButton).toHaveFocus();
    await userEvent.click(pendingButton);
    resolveRequest(jsonResponse(demoSession()));
    expect(await screen.findByRole("heading", { name: /sample audit workspace/i })).toBeVisible();
    expect(authCalls(fetchMock)).toHaveLength(1);
  });

  it("keeps tokens out of web storage", async () => {
    fetchMock.mockResolvedValue(jsonResponse(demoSession()));
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));
    await screen.findByRole("heading", { name: /sample audit workspace/i });

    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("explains a rate-limited request and lets the user retry", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(
        {
          detail: "Too many demo sessions requested. Try again later.",
          error_code: "AUTH_DEMO_RATE_LIMITED",
        },
        { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "3600" } },
      ),
    );
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    const alert = await screen.findByRole("alert");
    // The server's own "Try again later." must not be followed by a second retry sentence.
    expect(alert.textContent).toBe("Too many demo sessions requested. Try again in about 60 minutes.");
    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeEnabled();
    expect(screen.queryByRole("heading", { name: /sample audit workspace/i })).toBeNull();
  });

  it("reports an unreachable server", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to reach/i);
    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeEnabled();
  });

  it("sends visitors without a session from the workspace back to the login page and opens the auth modal", () => {
    renderApp("/workspace");

    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    expect(screen.getByRole("dialog")).toBeVisible();
    expect(screen.queryByRole("heading", { name: /sample audit workspace/i })).toBeNull();
  });
});

describe("landing layout and authentication modal", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("renders the GitHub link, demo caption, and 3 system pillars, and translates them on language switch", async () => {
    renderApp();

    const github = screen.getByRole("link", { name: /github/i });
    expect(github).toHaveAttribute("href", "https://github.com/Jos3Vitor34/quantis-cloud");
    expect(github).toHaveAttribute("target", "_blank");
    expect(github).toHaveAttribute("rel", "noopener noreferrer");

    expect(
      screen.getByText("No sign-up • Sample data preloaded • 1-hour session"),
    ).toBeVisible();
    expect(screen.getByText("Duplicates & outliers")).toBeVisible();
    expect(screen.getByText("Benford’s Law")).toBeVisible();
    expect(screen.getByText("AI executive summary")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Português (Brasil)" }));

    expect(screen.getByRole("button", { name: "Explorar demonstração (1 clique)" })).toBeVisible();
    expect(
      screen.getByText("Sem cadastro • Dados de exemplo prontos • Sessão de 1 hora"),
    ).toBeVisible();
    expect(screen.getByText("Duplicidades e outliers")).toBeVisible();
    expect(screen.getByText("Lei de Benford")).toBeVisible();
    expect(screen.getByText("Parecer executivo com IA")).toBeVisible();
  });

  it("opens the authentication modal from the header and closes it via X button, Escape, and backdrop", async () => {
    renderApp();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Open & close via X button
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(screen.getByRole("dialog")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /^close$/i }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Open & close via Escape key
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(screen.getByRole("dialog")).toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Open & close via backdrop click
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(screen.getByRole("dialog")).toBeVisible();
    await userEvent.click(screen.getByTestId("auth-modal-backdrop"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("allows creating an account inside the auth modal and transitions back to sign-in", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardUser(), { status: 201 }));
    renderApp();

    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("tab", { name: /create an account/i }));

    await userEvent.type(within(dialog).getByLabelText(/^email$/i), EMAIL);
    await userEvent.type(within(dialog).getByLabelText(/^password$/i), PASSWORD);
    await userEvent.click(within(dialog).getByRole("button", { name: /^create account$/i }));

    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Account created. Sign in to continue.",
    );
    expect(within(dialog).getByLabelText(/^email$/i)).toHaveValue(EMAIL);
  });
});

const LOGIN_URL = `${API_BASE_URL}/api/v1/auth/login`;
const REGISTER_URL = `${API_BASE_URL}/api/v1/auth/register`;
const EMAIL = "analyst@quantis.io";
const PASSWORD = "Passw0rd1";

function standardUser(): UserResponse {
  const timestamp = new Date().toISOString();
  return {
    id: "a1b2c3d4-0b0e-4a43-9c53-8a5d3a3b8f22",
    email: EMAIL,
    is_demo: false,
    created_at: timestamp,
    updated_at: timestamp,
  };
}

function standardSession(): TokenResponse {
  return {
    access_token: "standard-access-token",
    refresh_token: "standard-refresh-token",
    token_type: "bearer",
    expires_in: 900,
    user: standardUser(),
  };
}

function errorResponse(
  status: number,
  detail: string,
  errorCode: ErrorResponse["error_code"],
): Response {
  return jsonResponse({ detail, error_code: errorCode }, { status });
}

/** The parsed JSON body of the first recorded fetch call. */
function sentBody(fetchMock: { mock: { calls: Parameters<typeof fetch>[] } }): unknown {
  const body = fetchMock.mock.calls[0]?.[1]?.body;
  if (typeof body !== "string") {
    throw new Error("expected a JSON string body");
  }
  return JSON.parse(body);
}

function emailField(): HTMLElement {
  return screen.getByLabelText(/^email$/i);
}

function passwordField(): HTMLElement {
  return screen.getByLabelText(/^password$/i);
}

async function fillCredentials(email: string, password: string): Promise<void> {
  if (email !== "") {
    await userEvent.type(emailField(), email);
  }
  if (password !== "") {
    await userEvent.type(passwordField(), password);
  }
}

async function openSignInModal(): Promise<HTMLElement> {
  await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
  return screen.getByRole("dialog");
}

function submitSignInButton(): HTMLElement {
  return within(screen.getByRole("dialog")).getByRole("button", { name: /^sign in$/i });
}

describe("standard sign-in", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("offers an e-mail and password form inside the sign-in modal alongside the demo button", async () => {
    renderApp();

    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeEnabled();
    await openSignInModal();

    expect(emailField()).toHaveAttribute("type", "email");
    expect(passwordField()).toHaveAttribute("type", "password");
    expect(passwordField()).toHaveAttribute("autocomplete", "current-password");
    expect(submitSignInButton()).toBeEnabled();
  });

  it("signs in with an unauthenticated JSON POST to /api/v1/auth/login", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();

    await openSignInModal();
    await fillCredentials(` ${EMAIL} `, PASSWORD);
    await userEvent.click(submitSignInButton());

    await waitFor(() => {
      expect(authCalls(fetchMock)).toHaveLength(1);
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(LOGIN_URL);
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).has("Authorization")).toBe(false);
    expect(sentBody(fetchMock)).toEqual({ email: EMAIL, password: PASSWORD });
  });

  it("opens the workspace without the demo banner and names the signed-in account", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();

    await openSignInModal();
    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(submitSignInButton());

    expect(await screen.findByRole("heading", { name: /your workspace/i })).toBeVisible();
    expect(screen.getByText(EMAIL)).toBeVisible();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /end demo session/i })).not.toBeInTheDocument();
  });

  it("lets a signed-in user sign out and returns to the login page", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();
    await openSignInModal();
    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(submitSignInButton());

    await userEvent.click(await screen.findByRole("button", { name: /^sign out$/i }));

    expect(await screen.findByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await openSignInModal();
    expect(emailField()).toHaveValue("");
  });

  it("asks for missing fields without calling the server and focuses the first one", async () => {
    renderApp();

    await openSignInModal();
    await userEvent.click(submitSignInButton());

    expect(fetchMock).not.toHaveBeenCalled();
    expect(emailField()).toBeInvalid();
    expect(emailField()).toHaveAccessibleDescription("Enter your email address.");
    expect(passwordField()).toBeInvalid();
    expect(passwordField()).toHaveAccessibleDescription("Enter your password.");
    expect(emailField()).toHaveFocus();
  });

  it("does not enforce password rules on sign-in", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(401, "Invalid email or password.", "AUTH_INVALID_CREDENTIALS"),
    );
    renderApp();

    await openSignInModal();
    await fillCredentials(EMAIL, "x");
    await userEvent.click(submitSignInButton());

    // A one-character password is still sent: only registration enforces complexity.
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
  });

  it("says the credentials are wrong without saying which one, keeping the e-mail", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(401, "Invalid email or password.", "AUTH_INVALID_CREDENTIALS"),
    );
    renderApp();

    await openSignInModal();
    await fillCredentials(EMAIL, "Wr0ngPassword");
    await userEvent.click(submitSignInButton());

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
    expect(emailField()).toHaveValue(EMAIL);
    expect(passwordField()).toHaveValue("");
    expect(passwordField()).toHaveFocus();
    expect(submitSignInButton()).toBeEnabled();
  });

  it("sends demo-style addresses to the server like any other so they get the same 401", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(401, "Invalid email or password.", "AUTH_INVALID_CREDENTIALS"),
    );
    renderApp();

    await openSignInModal();
    await fillCredentials("demo-1234@demo.quantis.local", PASSWORD);
    await userEvent.click(submitSignInButton());

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("keeps focus on the button and ignores repeat clicks while signing in", async () => {
    let resolveRequest: (response: Response) => void = () => undefined;
    fetchMock.mockReturnValue(
      new Promise<Response>((resolve) => {
        resolveRequest = resolve;
      }),
    );
    renderApp();
    await openSignInModal();
    await fillCredentials(EMAIL, PASSWORD);

    await userEvent.click(submitSignInButton());

    const pending = screen.getByRole("button", { name: /signing in/i });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    expect(pending).not.toHaveAttribute("disabled");
    await userEvent.click(pending);
    resolveRequest(jsonResponse(standardSession()));
    expect(await screen.findByRole("heading", { name: /your workspace/i })).toBeVisible();
    expect(authCalls(fetchMock)).toHaveLength(1);
  });

  it("reports an unreachable server and keeps what was typed", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp();

    await openSignInModal();
    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(submitSignInButton());

    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to reach/i);
    expect(emailField()).toHaveValue(EMAIL);
    expect(passwordField()).toHaveValue(PASSWORD);
  });

  it("keeps tokens and the password out of web storage", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();

    await openSignInModal();
    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(submitSignInButton());
    await screen.findByRole("heading", { name: /your workspace/i });

    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });
});

describe("registration", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const CREATE = { name: /^create account$/i };

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("is reachable from the auth modal and switches back to sign-in", async () => {
    renderApp();

    const dialog = await openSignInModal();
    await userEvent.click(within(dialog).getByRole("button", { name: /create an account/i }));

    expect(within(dialog).getByRole("heading", { name: /create your account/i })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: /^sign in$/i }));
    expect(within(dialog).getByRole("heading", { name: /sign in to your account/i })).toBeVisible();
  });

  it("states the password rules up front and ties them to the field", () => {
    renderApp("/register");

    expect(passwordField()).toHaveAttribute("autocomplete", "new-password");
    expect(passwordField()).toHaveAccessibleDescription(
      "At least 8 characters, with a letter and a number.",
    );
  });

  const RETENTION =
    "We keep your 25 newest audits and 25 newest batches for 30 days. If our storage fills up, the oldest are deleted sooner.";

  it("says how long and how much it keeps, before the account is created", () => {
    renderApp("/register");

    expect(screen.getByText(RETENTION)).toBeVisible();
    expect(screen.getByRole("button", CREATE)).toHaveAccessibleDescription(RETENTION);
  });

  it("says the same in the sign-up modal", async () => {
    renderApp("/");
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /create an account/i }));

    expect(within(dialog).getByText(RETENTION)).toBeVisible();
    expect(within(dialog).getByRole("button", CREATE)).toHaveAccessibleDescription(RETENTION);
  });

  it("registers with a JSON POST to /api/v1/auth/register", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardUser(), { status: 201 }));
    renderApp("/register");

    await fillCredentials(` ${EMAIL} `, PASSWORD);
    await userEvent.click(screen.getByRole("button", CREATE));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(REGISTER_URL);
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).has("Authorization")).toBe(false);
    expect(sentBody(fetchMock)).toEqual({ email: EMAIL, password: PASSWORD });
  });

  it("confirms the new account on the sign-in form, with the e-mail filled in", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardUser(), { status: 201 }));
    renderApp("/register");

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", CREATE));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Account created. Sign in to continue.",
    );
    expect(emailField()).toHaveValue(EMAIL);
    expect(passwordField()).toHaveValue("");
    expect(screen.queryByRole("heading", { name: /your workspace/i })).not.toBeInTheDocument();
  });

  it.each([
    ["a malformed e-mail", "nope", PASSWORD, "Enter a valid email address.", "email"],
    ["a missing e-mail", "", PASSWORD, "Enter your email address.", "email"],
    ["a short password", EMAIL, "short1", "Use at least 8 characters.", "password"],
    ["a password without a number", EMAIL, "hunter-secret", "Include a number.", "password"],
    ["a password without a letter", EMAIL, "12345678", "Include a letter.", "password"],
    ["an over-long password", EMAIL, `${"a".repeat(128)}1`, "Use at most 128 characters.", "password"],
  ])("rejects %s before calling the server", async (_name, email, password, message, field) => {
    renderApp("/register");

    await fillCredentials(email, password);
    await userEvent.click(screen.getByRole("button", CREATE));

    expect(fetchMock).not.toHaveBeenCalled();
    const input = field === "email" ? emailField() : passwordField();
    expect(input).toBeInvalid();
    expect(input).toHaveAccessibleDescription(expect.stringContaining(message));
    expect(input).toHaveFocus();
  });

  it("reports an address that is already registered next to the e-mail field", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(409, "An account with this email already exists.", "AUTH_EMAIL_ALREADY_EXISTS"),
    );
    renderApp("/register");

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", CREATE));

    await waitFor(() => {
      expect(emailField()).toBeInvalid();
    });
    expect(emailField()).toHaveAccessibleDescription(
      expect.stringContaining("An account with this email already exists."),
    );
    expect(emailField()).toHaveFocus();
    expect(emailField()).toHaveValue(EMAIL);
  });

  it("maps server validation errors to fields by their location, not their wording", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(
        422,
        "body.password: Something the client has never heard of; body.email: Another message",
        "VALIDATION_ERROR",
      ),
    );
    renderApp("/register");

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", CREATE));

    await waitFor(() => {
      expect(passwordField()).toBeInvalid();
    });
    expect(emailField()).toBeInvalid();
    expect(passwordField()).toHaveAccessibleDescription(
      expect.stringContaining("Something the client has never heard of"),
    );
    expect(emailField()).toHaveAccessibleDescription(expect.stringContaining("Another message"));
  });

  it("falls back to an alert when a 422 names no known field", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(422, "body.is_demo: Extra inputs are not permitted", "VALIDATION_ERROR"),
    );
    renderApp("/register");

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", CREATE));

    expect(await screen.findByRole("alert")).toBeVisible();
    expect(emailField()).toBeValid();
    expect(passwordField()).toBeValid();
  });

  it("reports an unreachable server and keeps what was typed", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp("/register");

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", CREATE));

    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to reach/i);
    expect(emailField()).toHaveValue(EMAIL);
    expect(passwordField()).toHaveValue(PASSWORD);
    expect(screen.getByRole("button", CREATE)).toBeEnabled();
  });

  it("ignores repeat clicks while the account is being created", async () => {
    let resolveRequest: (response: Response) => void = () => undefined;
    fetchMock.mockReturnValue(
      new Promise<Response>((resolve) => {
        resolveRequest = resolve;
      }),
    );
    renderApp("/register");
    await fillCredentials(EMAIL, PASSWORD);

    await userEvent.click(screen.getByRole("button", CREATE));
    const pending = screen.getByRole("button", { name: /creating account/i });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(pending);
    resolveRequest(jsonResponse(standardUser(), { status: 201 }));

    expect(await screen.findByRole("status")).toBeVisible();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

// --- US3: automatic session renewal and server-side sign-out ------------------------------------

const REFRESH_URL = `${API_BASE_URL}/api/v1/auth/refresh`;
const LOGOUT_URL = `${API_BASE_URL}/api/v1/auth/logout`;
const ME_URL = `${API_BASE_URL}/api/v1/auth/me`;
const LOGOUT_ALL_URL = `${API_BASE_URL}/api/v1/auth/logout-all`;
const CHANGE_PASSWORD_URL = `${API_BASE_URL}/api/v1/auth/change-password`;
const LOGGED_OUT: MessageResponse = { message: "Session terminated successfully." };
const LOGGED_OUT_EVERYWHERE: MessageResponse = { message: "All sessions terminated successfully." };
const PASSWORD_CHANGE = { current_password: PASSWORD, new_password: "N3wPassword" };

function renewedSession(): TokenResponse {
  return {
    ...standardSession(),
    access_token: "renewed-access-token",
    refresh_token: "renewed-refresh-token",
  };
}

type Handler = (init: RequestInit | undefined) => Response | Promise<Response>;

/** Answers each request by URL; anything unexpected fails the test instead of hanging. */
function routeFetch(fetchMock: ReturnType<typeof vi.fn<typeof fetch>>, routes: Record<string, Handler>) {
  fetchMock.mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const handler = routes[url];
    if (handler === undefined) {
      return Promise.reject(new Error(`unexpected request to ${url}`));
    }
    return Promise.resolve(handler(init));
  });
}

function bearerOf(init: RequestInit | undefined): string | null {
  return new Headers(init?.headers).get("Authorization");
}

/** `/me` accepts only the renewed access token; the original one has expired. */
const profileForRenewedToken: Handler = (init) =>
  bearerOf(init) === "Bearer renewed-access-token"
    ? jsonResponse(standardUser())
    : errorResponse(401, "Access token has expired.", "AUTH_TOKEN_EXPIRED");

function callsTo(fetchMock: { mock: { calls: Parameters<typeof fetch>[] } }, url: string) {
  return fetchMock.mock.calls.filter(([target]) => target === url);
}

function bodyOf(call: Parameters<typeof fetch> | undefined): unknown {
  const body = call?.[1]?.body;
  if (typeof body !== "string") {
    throw new Error("expected a JSON string body");
  }
  return JSON.parse(body);
}

async function report(action: Promise<void>, done: string): Promise<string> {
  try {
    await action;
    return done;
  } catch (caught) {
    return `failed: ${describeError(caught)}`;
  }
}

/** Stands in for any screen that makes authenticated calls. */
function Probe() {
  const { session, sessionEnd, signIn, signOut, signOutAll, changePassword, authorizedRequest } =
    useAuth();
  const [outcome, setOutcome] = useState("nothing loaded");

  async function loadProfile(): Promise<string> {
    try {
      const user = await authorizedRequest((accessToken) => getCurrentUser(accessToken));
      return `loaded ${user.email}`;
    } catch (caught) {
      return `failed: ${describeError(caught)}`;
    }
  }

  return (
    <div>
      <p>{session === null ? "signed out" : `signed in as ${session.user.email}`}</p>
      <p>{outcome}</p>
      {sessionEnd !== null && <p>{`reason: ${sessionEnd}`}</p>}
      <button
        type="button"
        onClick={() => {
          void signIn({ email: EMAIL, password: PASSWORD });
        }}
      >
        Sign in
      </button>
      <button
        type="button"
        onClick={() => {
          void loadProfile().then(setOutcome);
        }}
      >
        Load profile
      </button>
      <button
        type="button"
        onClick={() => {
          void Promise.all([loadProfile(), loadProfile()]).then((results) => {
            setOutcome(results.join(" | "));
          });
        }}
      >
        Load profile twice
      </button>
      <button
        type="button"
        onClick={() => {
          void signOut();
        }}
      >
        Sign out
      </button>
      <button
        type="button"
        onClick={() => {
          void report(signOutAll(), "signed out everywhere").then(setOutcome);
        }}
      >
        Sign out everywhere
      </button>
      <button
        type="button"
        onClick={() => {
          void report(changePassword(PASSWORD_CHANGE), "password changed").then(setOutcome);
        }}
      >
        Change password
      </button>
    </div>
  );
}

async function renderSignedInProbe(): Promise<void> {
  render(
    <MemoryRouter>
      <AuthProvider>
        <Probe />
      </AuthProvider>
    </MemoryRouter>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByText(`signed in as ${EMAIL}`);
}

describe("automatic session renewal", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const LOAD = { name: "Load profile" };

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the current access token and does not renew while it is accepted", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: () => jsonResponse(standardUser()),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText(`loaded ${EMAIL}`)).toBeVisible();
    expect(bearerOf(callsTo(fetchMock, ME_URL)[0]?.[1])).toBe("Bearer standard-access-token");
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(0);
  });

  it("renews the session after an expired-token 401 and retries the request once", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: () => jsonResponse(renewedSession()),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText(`loaded ${EMAIL}`)).toBeVisible();
    const refreshCalls = callsTo(fetchMock, REFRESH_URL);
    expect(refreshCalls).toHaveLength(1);
    expect(refreshCalls[0]?.[1]?.method).toBe("POST");
    expect(bearerOf(refreshCalls[0]?.[1])).toBeNull();
    expect(bodyOf(refreshCalls[0])).toEqual({ refresh_token: "standard-refresh-token" });
    const meCalls = callsTo(fetchMock, ME_URL);
    expect(meCalls.map(([, init]) => bearerOf(init))).toEqual([
      "Bearer standard-access-token",
      "Bearer renewed-access-token",
    ]);
    // The user never left their screen.
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
  });

  it("keeps the rotated tokens, so the next renewal presents the newest refresh token", async () => {
    let renewals = 0;
    let liveAccessToken: string | null = null; // null: every access token has expired
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: (init) =>
        liveAccessToken !== null && bearerOf(init) === `Bearer ${liveAccessToken}`
          ? jsonResponse(standardUser())
          : errorResponse(401, "Access token has expired.", "AUTH_TOKEN_EXPIRED"),
      [REFRESH_URL]: () => {
        renewals += 1;
        liveAccessToken = `access-${String(renewals)}`;
        return jsonResponse({
          ...standardSession(),
          access_token: liveAccessToken,
          refresh_token: `refresh-${String(renewals)}`,
        });
      },
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));
    await screen.findByText(`loaded ${EMAIL}`);
    liveAccessToken = null; // fifteen minutes later, the renewed access token has expired too
    await userEvent.click(screen.getByRole("button", LOAD));
    await waitFor(() => {
      expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(2);
    });

    const bodies = callsTo(fetchMock, REFRESH_URL).map((call) => bodyOf(call));
    expect(bodies).toEqual([
      { refresh_token: "standard-refresh-token" },
      { refresh_token: "refresh-1" },
    ]);
  });

  it("shares one renewal between simultaneous 401s, because a refresh token works only once", async () => {
    let resolveRefresh: (response: Response) => void = () => undefined;
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: () =>
        new Promise<Response>((resolve) => {
          resolveRefresh = resolve;
        }),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", { name: "Load profile twice" }));
    await waitFor(() => {
      expect(callsTo(fetchMock, ME_URL)).toHaveLength(2);
    });
    resolveRefresh(jsonResponse(renewedSession()));

    expect(await screen.findByText(`loaded ${EMAIL} | loaded ${EMAIL}`)).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(1);
    expect(callsTo(fetchMock, ME_URL)).toHaveLength(4);
  });

  it("gives up after one retry instead of looping on a persistent 401", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: () => errorResponse(401, "Invalid access token.", "AUTH_TOKEN_INVALID"),
      [REFRESH_URL]: () => jsonResponse(renewedSession()),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText("failed: Invalid access token.")).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(1);
    expect(callsTo(fetchMock, ME_URL)).toHaveLength(2);
  });

  it("ends the session when the refresh token is refused", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: () =>
        errorResponse(401, "Refresh token has been revoked.", "AUTH_TOKEN_REVOKED"),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText("failed: Refresh token has been revoked.")).toBeVisible();
    expect(screen.getByText("signed out")).toBeVisible();
    expect(callsTo(fetchMock, ME_URL)).toHaveLength(1); // no retry without a new token
  });

  it("keeps the session when the renewal could not reach the server", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText(/failed: unable to reach/i)).toBeVisible();
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
  });

  it("ends an expired demo session without trying to renew it", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: () => errorResponse(401, "Demo session has expired.", "AUTH_DEMO_SESSION_EXPIRED"),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText("failed: Demo session has expired.")).toBeVisible();
    expect(screen.getByText("signed out")).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(0);
  });

  it.each([
    ["a server error", errorResponse(500, "Boom.", "VALIDATION_ERROR")],
    ["a rate limit", errorResponse(429, "Slow down.", "AUTH_RATE_LIMITED")],
  ])("does not renew the session for %s", async (_name, failure) => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: () => failure.clone(),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText(/^failed:/)).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(0);
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
  });

  it("rejects authenticated requests made without a session, without calling the server", async () => {
    render(
      <MemoryRouter>
        <AuthProvider>
          <Probe />
        </AuthProvider>
      </MemoryRouter>,
    );

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText(/^failed:/)).toBeVisible();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps renewed tokens out of web storage", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: () => jsonResponse(renewedSession()),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));
    await screen.findByText(`loaded ${EMAIL}`);

    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("signs out with the newest refresh token when a renewal is still in flight", async () => {
    let resolveRefresh: (response: Response) => void = () => undefined;
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: () =>
        new Promise<Response>((resolve) => {
          resolveRefresh = resolve;
        }),
      [LOGOUT_URL]: () => jsonResponse(LOGGED_OUT),
    });
    await renderSignedInProbe();
    await userEvent.click(screen.getByRole("button", LOAD));
    await waitFor(() => {
      expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(1);
    });

    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(callsTo(fetchMock, LOGOUT_URL)).toHaveLength(0); // waits for the rotation to land
    resolveRefresh(jsonResponse(renewedSession()));

    await screen.findByText("signed out");
    // Revoking the already-rotated token would leave its successor alive on the server.
    expect(bodyOf(callsTo(fetchMock, LOGOUT_URL)[0])).toEqual({
      refresh_token: "renewed-refresh-token",
    });
  });
});

describe("signing out", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  async function openWorkspaceAsStandardUser(): Promise<void> {
    renderApp();
    await openSignInModal();
    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(submitSignInButton());
    await screen.findByRole("heading", { name: /your workspace/i });
  }

  it("revokes the refresh token on the server, then returns to the login page", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_URL]: () => jsonResponse(LOGGED_OUT),
    });
    await openWorkspaceAsStandardUser();

    await userEvent.click(screen.getByRole("button", { name: /^sign out$/i }));

    expect(await screen.findByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    const logoutCalls = callsTo(fetchMock, LOGOUT_URL);
    expect(logoutCalls).toHaveLength(1);
    expect(logoutCalls[0]?.[1]?.method).toBe("POST");
    expect(bodyOf(logoutCalls[0])).toEqual({ refresh_token: "standard-refresh-token" });
    await openSignInModal();
    expect(emailField()).toHaveValue("");
  });

  it("keeps the workspace open until the server has answered", async () => {
    let resolveLogout: (response: Response) => void = () => undefined;
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_URL]: () =>
        new Promise<Response>((resolve) => {
          resolveLogout = resolve;
        }),
    });
    await openWorkspaceAsStandardUser();

    await userEvent.click(screen.getByRole("button", { name: /^sign out$/i }));

    // aria-disabled, not `disabled`: keyboard focus must stay on the button.
    const pending = screen.getByRole("button", { name: /signing out/i });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    expect(pending).toHaveFocus();
    expect(screen.getByRole("heading", { name: /your workspace/i })).toBeVisible();
    resolveLogout(jsonResponse(LOGGED_OUT));
    expect(await screen.findByRole("button", { name: DEMO_BUTTON })).toBeVisible();
  });

  it("sends one logout however often the button is pressed", async () => {
    let resolveLogout: (response: Response) => void = () => undefined;
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_URL]: () =>
        new Promise<Response>((resolve) => {
          resolveLogout = resolve;
        }),
    });
    await openWorkspaceAsStandardUser();

    await userEvent.click(screen.getByRole("button", { name: /^sign out$/i }));
    await userEvent.click(screen.getByRole("button", { name: /signing out/i }));
    resolveLogout(jsonResponse(LOGGED_OUT));

    await screen.findByRole("button", { name: DEMO_BUTTON });
    expect(callsTo(fetchMock, LOGOUT_URL)).toHaveLength(1);
  });

  it("revokes a demo session too", async () => {
    routeFetch(fetchMock, {
      [`${API_BASE_URL}/api/v1/auth/demo`]: () => jsonResponse(demoSession()),
      [LOGOUT_URL]: () => jsonResponse(LOGGED_OUT),
    });
    renderApp();
    await userEvent.click(screen.getByRole("button", { name: DEMO_BUTTON }));

    await userEvent.click(await screen.findByRole("button", { name: /end demo session/i }));

    expect(await screen.findByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    expect(bodyOf(callsTo(fetchMock, LOGOUT_URL)[0])).toEqual({
      refresh_token: "refresh-token-value",
    });
  });

  it("still signs the user out when the server cannot be reached", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_URL]: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    await openWorkspaceAsStandardUser();

    await userEvent.click(screen.getByRole("button", { name: /^sign out$/i }));

    expect(await screen.findByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    expect(screen.queryByRole("heading", { name: /your workspace/i })).toBeNull();
  });

  it("still signs the user out when the server no longer recognizes the token", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_URL]: () => errorResponse(401, "Refresh token is invalid.", "AUTH_TOKEN_INVALID"),
    });
    await openWorkspaceAsStandardUser();

    await userEvent.click(screen.getByRole("button", { name: /^sign out$/i }));

    expect(await screen.findByRole("button", { name: DEMO_BUTTON })).toBeVisible();
  });
});

/** A response the test sends when it chooses to. */
function heldResponse(): { answer: Handler; send: (response: Response) => void } {
  let send: (response: Response) => void = () => undefined;
  const response = new Promise<Response>((resolve) => {
    send = resolve;
  });
  return { answer: () => response, send: (value) => { send(value); } };
}

describe("a revoked session", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const LOAD = { name: "Load profile" };
  const revoked: Handler = () =>
    errorResponse(401, "Access token has been revoked.", "AUTH_TOKEN_REVOKED");

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("ends at once, without a renewal that could only be refused", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: revoked,
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", LOAD));

    expect(await screen.findByText("failed: Access token has been revoked.")).toBeVisible();
    expect(screen.getByText("signed out")).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(0);
    expect(callsTo(fetchMock, ME_URL)).toHaveLength(1);
  });
});

describe("changing the password", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const CHANGE = { name: "Change password" };
  const LOAD = { name: "Load profile" };

  function changedSession(): TokenResponse {
    return {
      ...standardSession(),
      access_token: "changed-access-token",
      refresh_token: "changed-refresh-token",
    };
  }

  /** `/me` once the password has changed: the tokens from before are revoked. */
  const profileAfterTheChange: Handler = (init) =>
    bearerOf(init) === "Bearer changed-access-token"
      ? jsonResponse(standardUser())
      : errorResponse(401, "Access token has been revoked.", "AUTH_TOKEN_REVOKED");

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps this device signed in with the tokens the server sent back", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [CHANGE_PASSWORD_URL]: () => jsonResponse(changedSession()),
      [ME_URL]: profileAfterTheChange,
      [LOGOUT_URL]: () => jsonResponse(LOGGED_OUT),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", CHANGE));

    expect(await screen.findByText("password changed")).toBeVisible();
    const [call] = callsTo(fetchMock, CHANGE_PASSWORD_URL);
    expect(bearerOf(call?.[1])).toBe("Bearer standard-access-token");
    expect(bodyOf(call)).toEqual(PASSWORD_CHANGE);
    await userEvent.click(screen.getByRole("button", LOAD));
    expect(await screen.findByText(`loaded ${EMAIL}`)).toBeVisible();
    expect(callsTo(fetchMock, ME_URL)).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByText("signed out");
    expect(bodyOf(callsTo(fetchMock, LOGOUT_URL)[0])).toEqual({
      refresh_token: "changed-refresh-token",
    });
  });

  it("keeps the session and its tokens when the current password is wrong", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [CHANGE_PASSWORD_URL]: () =>
        errorResponse(403, "Current password is incorrect.", "AUTH_INVALID_CREDENTIALS"),
      [ME_URL]: () => jsonResponse(standardUser()),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", CHANGE));

    expect(await screen.findByText("failed: Current password is incorrect.")).toBeVisible();
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", LOAD));
    await screen.findByText(`loaded ${EMAIL}`);
    expect(bearerOf(callsTo(fetchMock, ME_URL)[0]?.[1])).toBe("Bearer standard-access-token");
  });

  it("renews an expired access token first, then changes the password", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [REFRESH_URL]: () => jsonResponse(renewedSession()),
      [CHANGE_PASSWORD_URL]: (init) =>
        bearerOf(init) === "Bearer renewed-access-token"
          ? jsonResponse(changedSession())
          : errorResponse(401, "Access token has expired.", "AUTH_TOKEN_EXPIRED"),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", CHANGE));

    expect(await screen.findByText("password changed")).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(1);
  });

  it("does not call the change unconfirmed when the renewal before it got no answer", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [CHANGE_PASSWORD_URL]: () =>
        errorResponse(401, "Access token has expired.", "AUTH_TOKEN_EXPIRED"),
      [REFRESH_URL]: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", CHANGE));

    expect(await screen.findByText(/^failed: unable to reach the server/i)).toBeVisible();
  });

  // The server revokes the old access token before its answer reaches the page, so a poll in
  // between is refused. That must not sign the user out of the device they are using.
  it("retries a request refused while the change is on its way, instead of signing out", async () => {
    const change = heldResponse();
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [CHANGE_PASSWORD_URL]: change.answer,
      [ME_URL]: profileAfterTheChange,
    });
    await renderSignedInProbe();
    await userEvent.click(screen.getByRole("button", CHANGE));

    await userEvent.click(screen.getByRole("button", LOAD));
    await waitFor(() => {
      expect(callsTo(fetchMock, ME_URL)).toHaveLength(1);
    });
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
    change.send(jsonResponse(changedSession()));

    expect(await screen.findByText(`loaded ${EMAIL}`)).toBeVisible();
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
    expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(0);
  });

  it("blames the change, not another device, when its lost answer had revoked the session", async () => {
    const change = heldResponse();
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [CHANGE_PASSWORD_URL]: change.answer,
      [ME_URL]: profileAfterTheChange,
    });
    await renderSignedInProbe();
    await userEvent.click(screen.getByRole("button", CHANGE));
    await userEvent.click(screen.getByRole("button", LOAD));
    await waitFor(() => {
      expect(callsTo(fetchMock, ME_URL)).toHaveLength(1);
    });

    change.send(new Response("Bad gateway", { status: 502 }));

    expect(await screen.findByText("reason: password_unconfirmed")).toBeVisible();
    expect(screen.getByText("signed out")).toBeVisible();
  });

  it("waits for a renewal in flight, whose late answer would replace the new tokens", async () => {
    const renewal = heldResponse();
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: renewal.answer,
      [CHANGE_PASSWORD_URL]: () => jsonResponse(changedSession()),
    });
    await renderSignedInProbe();
    await userEvent.click(screen.getByRole("button", LOAD));
    await waitFor(() => {
      expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(1);
    });

    await userEvent.click(screen.getByRole("button", CHANGE));
    expect(callsTo(fetchMock, CHANGE_PASSWORD_URL)).toHaveLength(0);
    renewal.send(jsonResponse(renewedSession()));

    await screen.findByText("password changed");
    expect(bearerOf(callsTo(fetchMock, CHANGE_PASSWORD_URL)[0]?.[1])).toBe(
      "Bearer renewed-access-token",
    );
  });

  it("does not sign back in when the user signs out before the change has answered", async () => {
    const change = heldResponse();
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [CHANGE_PASSWORD_URL]: change.answer,
      [LOGOUT_URL]: () => jsonResponse(LOGGED_OUT),
    });
    await renderSignedInProbe();
    await userEvent.click(screen.getByRole("button", CHANGE));

    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    change.send(jsonResponse(changedSession()));

    expect(await screen.findByText("signed out")).toBeVisible();
    expect(screen.getByText("password changed")).toBeVisible();
    // Revoking the token from before the change would leave its successor alive on the server.
    expect(bodyOf(callsTo(fetchMock, LOGOUT_URL)[0])).toEqual({
      refresh_token: "changed-refresh-token",
    });
  });
});

describe("signing out of every device", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const EVERYWHERE = { name: "Sign out everywhere" };

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("ends every session on the server, then this one", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_ALL_URL]: () => jsonResponse(LOGGED_OUT_EVERYWHERE),
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", EVERYWHERE));

    expect(await screen.findByText("signed out")).toBeVisible();
    expect(screen.getByText("signed out everywhere")).toBeVisible();
    const calls = callsTo(fetchMock, LOGOUT_ALL_URL);
    expect(calls).toHaveLength(1);
    expect(bearerOf(calls[0]?.[1])).toBe("Bearer standard-access-token");
  });

  // Unlike a plain sign-out: saying "done" while the other devices are still in would be false.
  it("reports a failure and keeps the session, since the other devices are still signed in", async () => {
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [LOGOUT_ALL_URL]: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    await renderSignedInProbe();

    await userEvent.click(screen.getByRole("button", EVERYWHERE));

    expect(await screen.findByText(/^failed: unable to reach/i)).toBeVisible();
    expect(screen.getByText(`signed in as ${EMAIL}`)).toBeVisible();
  });

  it("waits for a renewal in flight, whose late answer would bring the session back", async () => {
    const renewal = heldResponse();
    routeFetch(fetchMock, {
      [LOGIN_URL]: () => jsonResponse(standardSession()),
      [ME_URL]: profileForRenewedToken,
      [REFRESH_URL]: renewal.answer,
      [LOGOUT_ALL_URL]: () => jsonResponse(LOGGED_OUT_EVERYWHERE),
    });
    await renderSignedInProbe();
    await userEvent.click(screen.getByRole("button", { name: "Load profile" }));
    await waitFor(() => {
      expect(callsTo(fetchMock, REFRESH_URL)).toHaveLength(1);
    });

    await userEvent.click(screen.getByRole("button", EVERYWHERE));
    expect(callsTo(fetchMock, LOGOUT_ALL_URL)).toHaveLength(0);
    renewal.send(jsonResponse(renewedSession()));

    expect(await screen.findByText("signed out")).toBeVisible();
    expect(bearerOf(callsTo(fetchMock, LOGOUT_ALL_URL)[0]?.[1])).toBe(
      "Bearer renewed-access-token",
    );
  });
});
