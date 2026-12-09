import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import { API_BASE_URL } from "../src/types/auth";
import type { TokenResponse } from "../src/types/auth";

function renderApp(path = "/"): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function demoSession(): TokenResponse {
  const timestamp = new Date().toISOString();
  return {
    access_token: "access",
    refresh_token: "refresh",
    token_type: "bearer",
    expires_in: 900,
    user: {
      id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
      email: "demo-5f0c1d6e@demo.quantis.local",
      is_demo: true,
      created_at: timestamp,
      updated_at: timestamp,
    },
  };
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function languageGroup(name: RegExp | string = "Language"): HTMLElement {
  return screen.getByRole("group", { name });
}

describe("language switch", () => {
  it.each(["/", "/register"])("is on %s with English pressed", (path) => {
    renderApp(path);
    const group = languageGroup();
    expect(within(group).getByRole("button", { name: "English" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(group).getByRole("button", { name: "Português (Brasil)" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(within(group).getByRole("button", { name: "English" })).toHaveTextContent("EN");
    expect(within(group).getByRole("button", { name: "Português (Brasil)" })).toHaveTextContent(
      "PT",
    );
  });

  it("switches to Portuguese, sets <html lang> and remembers the choice", async () => {
    renderApp();
    await userEvent.click(screen.getByRole("button", { name: "Português (Brasil)" }));

    const group = languageGroup("Idioma");
    expect(within(group).getByRole("button", { name: "Português (Brasil)" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(document.documentElement.lang).toBe("pt-BR");
    expect(localStorage.getItem("quantis.locale")).toBe("pt-BR");
  });

  it("is reachable and operable by keyboard", async () => {
    renderApp();
    const english = screen.getByRole("button", { name: "English" });
    const portuguese = screen.getByRole("button", { name: "Português (Brasil)" });
    const user = userEvent.setup();

    english.focus();
    await user.tab();
    expect(portuguese).toHaveFocus();
    await user.keyboard(" ");
    expect(portuguese).toHaveAttribute("aria-pressed", "true");
    await user.tab({ shift: true });
    expect(english).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(english).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps a typed value across a switch", async () => {
    renderApp();
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    const email = screen.getByLabelText(/^email/i);
    await userEvent.type(email, "auditor@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Português (Brasil)" }));
    expect(screen.getByDisplayValue("auditor@example.com")).toBeInTheDocument();
  });

  it("is in the workspace header", async () => {
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url === `${API_BASE_URL}/api/v1/auth/demo`) {
        return Promise.resolve(json(demoSession()));
      }
      return Promise.resolve(json({ items: [], total: 0 }));
    });
    renderApp();
    await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));

    const header = await screen.findByRole("banner");
    expect(within(header).getByRole("group", { name: "Language" })).toBeInTheDocument();
    expect(within(header).getByRole("button", { name: "End demo session" })).toBeInTheDocument();
  });
});
