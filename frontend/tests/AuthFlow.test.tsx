import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import { API_BASE_URL } from "../src/types/auth";
import type { ErrorResponse, TokenResponse } from "../src/types/auth";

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

function jsonResponse(body: TokenResponse | ErrorResponse, init: ResponseInit = {}): Response {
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
