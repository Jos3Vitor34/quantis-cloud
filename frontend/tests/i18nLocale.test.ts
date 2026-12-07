import { afterEach, describe, expect, it, vi } from "vitest";

import { STORAGE_KEY, detectLocale, readStoredLocale, storeLocale } from "../src/i18n/locale";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("detectLocale", () => {
  it("prefers a valid stored choice over the browser", () => {
    expect(detectLocale("pt-BR", ["en-US"])).toBe("pt-BR");
    expect(detectLocale("en", ["pt-BR"])).toBe("en");
  });

  it("ignores an invalid stored value", () => {
    expect(detectLocale("fr", ["pt-PT"])).toBe("pt-BR");
    expect(detectLocale("fr", ["en-US"])).toBe("en");
  });

  it("maps any Portuguese browser language to pt-BR", () => {
    expect(detectLocale(null, ["pt"])).toBe("pt-BR");
    expect(detectLocale(null, ["PT-br"])).toBe("pt-BR");
    expect(detectLocale(null, ["pt-PT"])).toBe("pt-BR");
  });

  it("lets the first browser language decide", () => {
    expect(detectLocale(null, ["es", "pt-BR"])).toBe("en");
    expect(detectLocale(null, ["en-US"])).toBe("en");
  });

  it("falls back to English without browser languages", () => {
    expect(detectLocale(null, [])).toBe("en");
  });
});

describe("stored locale", () => {
  it("round-trips through localStorage under quantis.locale", () => {
    storeLocale("pt-BR");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("pt-BR");
    expect(STORAGE_KEY).toBe("quantis.locale");
    expect(readStoredLocale()).toBe("pt-BR");
  });

  it("swallows storage errors (private mode, blocked storage)", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => {
      storeLocale("pt-BR");
    }).not.toThrow();
    expect(readStoredLocale()).toBeNull();
  });
});
