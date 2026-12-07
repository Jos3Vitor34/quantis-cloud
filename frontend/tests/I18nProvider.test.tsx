import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { I18nProvider, useI18n } from "../src/i18n/I18nProvider";

function Probe() {
  const { locale, setLocale, t, format } = useI18n();
  return (
    <div>
      <p data-testid="label">{t.language.groupLabel}</p>
      <p data-testid="locale">{locale}</p>
      <p data-testid="count">{format.count(1234)}</p>
      <button
        type="button"
        onClick={() => {
          setLocale("en");
        }}
      >
        to-en
      </button>
    </div>
  );
}

function stubLanguages(languages: string[]) {
  vi.spyOn(navigator, "languages", "get").mockReturnValue(languages);
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  document.documentElement.lang = "";
});

describe("I18nProvider", () => {
  it("starts in Portuguese for a Portuguese browser and sets <html lang>", () => {
    stubLanguages(["pt-BR"]);
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("label")).toHaveTextContent("Idioma");
    expect(screen.getByTestId("count")).toHaveTextContent("1.234");
    expect(document.documentElement.lang).toBe("pt-BR");
  });

  it("stores nothing on detection alone", () => {
    stubLanguages(["pt-BR"]);
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(localStorage.length).toBe(0);
  });

  it("switches language, re-renders and remembers the choice", () => {
    stubLanguages(["pt-BR"]);
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    act(() => {
      screen.getByRole("button", { name: "to-en" }).click();
    });
    expect(screen.getByTestId("label")).toHaveTextContent("Language");
    expect(screen.getByTestId("locale")).toHaveTextContent("en");
    expect(document.documentElement.lang).toBe("en");
    expect(localStorage.getItem("quantis.locale")).toBe("en");
  });

  it("uses a stored choice over the browser", () => {
    stubLanguages(["en-US"]);
    localStorage.setItem("quantis.locale", "pt-BR");
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("label")).toHaveTextContent("Idioma");
  });

  it("still switches when storage is blocked", () => {
    stubLanguages(["pt-BR"]);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    act(() => {
      screen.getByRole("button", { name: "to-en" }).click();
    });
    expect(screen.getByTestId("label")).toHaveTextContent("Language");
  });

  it("renders English without a provider", () => {
    stubLanguages(["pt-BR"]);
    render(<Probe />);
    expect(screen.getByTestId("label")).toHaveTextContent("Language");
    expect(screen.getByTestId("locale")).toHaveTextContent("en");
  });
});
