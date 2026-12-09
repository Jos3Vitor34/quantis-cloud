import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import { App } from "../src/App";
import { I18nProvider } from "../src/i18n/I18nProvider";
import { API_BASE_URL } from "../src/types/auth";
import type { TokenResponse } from "../src/types/auth";

/** Makes the browser report these languages (jsdom says en-US). */
export function stubBrowserLanguages(languages: string[]): void {
  vi.spyOn(navigator, "languages", "get").mockReturnValue(languages);
}

/** The whole app at `path`, as a Portuguese-speaking visitor sees it. */
export function renderAppInPortuguese(path = "/"): void {
  stubBrowserLanguages(["pt-BR"]);
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

/** One component inside the language provider, in Portuguese. */
export function renderInPortuguese(ui: ReactElement): ReturnType<typeof render> {
  stubBrowserLanguages(["pt-BR"]);
  return render(<I18nProvider>{ui}</I18nProvider>);
}

export function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

type FetchMock = ReturnType<typeof vi.fn<typeof fetch>>;
export type Route = (init: RequestInit | undefined, url: URL) => Response | Promise<Response>;

export const TEST_API = (path: string): string => `${API_BASE_URL}/api/v1${path}`;

function demoTokens(): TokenResponse {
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

/**
 * Answers the workspace's requests by `METHOD path` (or bare path): a demo session, empty audit
 * and batch lists, plus `routes`. Anything else rejects, so an unexpected call fails the test.
 */
export function routeWorkspace(fetchMock: FetchMock, routes: Record<string, Route> = {}): void {
  const table: Record<string, Route> = {
    [`POST ${TEST_API("/auth/demo")}`]: () => jsonResponse(demoTokens()),
    [`GET ${TEST_API("/audits")}`]: () => jsonResponse({ items: [], total: 0 }),
    [`GET ${TEST_API("/batches")}`]: () => jsonResponse({ items: [], total: 0 }),
    ...routes,
  };
  fetchMock.mockImplementation((input, init) => {
    const href = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(href);
    const path = `${url.origin}${url.pathname}`;
    const handler = table[`${init?.method ?? "GET"} ${path}`] ?? table[path];
    if (handler === undefined) {
      return Promise.reject(new Error(`unexpected request to ${url.href}`));
    }
    return Promise.resolve(handler(init, url));
  });
}

/** Signs into the demo in Portuguese and waits for the workspace heading. */
export async function openDemoWorkspaceInPortuguese(): Promise<void> {
  renderAppInPortuguese();
  await userEvent.click(screen.getByRole("button", { name: /explorar demonstração \(1 clique\)/i }));
  await screen.findByRole("heading", { level: 1 });
}
