import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import { App } from "../src/App";
import { I18nProvider } from "../src/i18n/I18nProvider";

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
