import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import { API_BASE_URL } from "../src/types/auth";
import type { ErrorResponse, TokenResponse, UserResponse } from "../src/types/auth";

const DEMO_URL = `${API_BASE_URL}/api/v1/auth/demo`;
const DEMO_BUTTON = /1-click recruiter demo/i;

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

function jsonResponse(body: TokenResponse | UserResponse | ErrorResponse, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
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
      expect(fetchMock).toHaveBeenCalledTimes(1);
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
    expect(banner).toHaveTextContent(/1 hour/i);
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
    expect(fetchMock).toHaveBeenCalledTimes(1);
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

  it("sends visitors without a session from the workspace back to the login page", () => {
    renderApp("/workspace");

    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    expect(screen.queryByRole("heading", { name: /sample audit workspace/i })).toBeNull();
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

describe("standard sign-in", () => {
  const fetchMock = vi.fn<typeof fetch>();
  const SIGN_IN = { name: /^sign in$/i };

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("offers an e-mail and password form next to the demo button", () => {
    renderApp();

    expect(emailField()).toHaveAttribute("type", "email");
    expect(passwordField()).toHaveAttribute("type", "password");
    expect(passwordField()).toHaveAttribute("autocomplete", "current-password");
    expect(screen.getByRole("button", SIGN_IN)).toBeEnabled();
    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeEnabled();
  });

  it("signs in with an unauthenticated JSON POST to /api/v1/auth/login", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();

    await fillCredentials(` ${EMAIL} `, PASSWORD);
    await userEvent.click(screen.getByRole("button", SIGN_IN));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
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

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", SIGN_IN));

    expect(await screen.findByRole("heading", { name: /your workspace/i })).toBeVisible();
    expect(screen.getByText(EMAIL)).toBeVisible();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /end demo session/i })).not.toBeInTheDocument();
  });

  it("lets a signed-in user sign out and returns to the login page", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();
    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", SIGN_IN));

    await userEvent.click(await screen.findByRole("button", { name: /^sign out$/i }));

    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeVisible();
    expect(emailField()).toHaveValue("");
  });

  it("asks for missing fields without calling the server and focuses the first one", async () => {
    renderApp();

    await userEvent.click(screen.getByRole("button", SIGN_IN));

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

    await fillCredentials(EMAIL, "x");
    await userEvent.click(screen.getByRole("button", SIGN_IN));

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

    await fillCredentials(EMAIL, "Wr0ngPassword");
    await userEvent.click(screen.getByRole("button", SIGN_IN));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
    expect(emailField()).toHaveValue(EMAIL);
    expect(passwordField()).toHaveValue("");
    expect(passwordField()).toHaveFocus();
    expect(screen.getByRole("button", SIGN_IN)).toBeEnabled();
  });

  it("sends demo-style addresses to the server like any other so they get the same 401", async () => {
    fetchMock.mockResolvedValue(
      errorResponse(401, "Invalid email or password.", "AUTH_INVALID_CREDENTIALS"),
    );
    renderApp();

    await fillCredentials("demo-1234@demo.quantis.local", PASSWORD);
    await userEvent.click(screen.getByRole("button", SIGN_IN));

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
    await fillCredentials(EMAIL, PASSWORD);

    await userEvent.click(screen.getByRole("button", SIGN_IN));

    const pending = screen.getByRole("button", { name: /signing in/i });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    expect(pending).not.toHaveAttribute("disabled");
    await userEvent.click(pending);
    resolveRequest(jsonResponse(standardSession()));
    expect(await screen.findByRole("heading", { name: /your workspace/i })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("reports an unreachable server and keeps what was typed", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp();

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", SIGN_IN));

    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to reach/i);
    expect(emailField()).toHaveValue(EMAIL);
    expect(passwordField()).toHaveValue(PASSWORD);
  });

  it("keeps tokens and the password out of web storage", async () => {
    fetchMock.mockResolvedValue(jsonResponse(standardSession()));
    renderApp();

    await fillCredentials(EMAIL, PASSWORD);
    await userEvent.click(screen.getByRole("button", SIGN_IN));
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

  it("is reachable from the login page and links back to sign-in", async () => {
    renderApp();

    await userEvent.click(screen.getByRole("link", { name: /create an account/i }));

    expect(screen.getByRole("heading", { name: /create your account/i })).toBeVisible();
    await userEvent.click(screen.getByRole("link", { name: /^sign in$/i }));
    expect(screen.getByRole("button", { name: DEMO_BUTTON })).toBeVisible();
  });

  it("states the password rules up front and ties them to the field", () => {
    renderApp("/register");

    expect(passwordField()).toHaveAttribute("autocomplete", "new-password");
    expect(passwordField()).toHaveAccessibleDescription(
      "At least 8 characters, with a letter and a number.",
    );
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
