import { describe, expect, it } from "vitest";

import { formattersFor } from "../src/i18n/format";

/** Intl may separate a currency symbol with a no-break space. */
function plain(text: string): string {
  return text.replace(/[\u00a0\u202f]/g, " ");
}

describe("English formatters reproduce the current output", () => {
  const format = formattersFor("en");

  it("formats counts, decimals and percentages", () => {
    expect(format.count(1234567)).toBe("1,234,567");
    expect(format.decimal(1234.5678)).toBe("1,234.57");
    expect(format.decimal(-5)).toBe("−5");
    expect(format.amount(12480)).toBe("12,480.00");
    expect(format.percent(0.301)).toBe("30.1%");
    expect(format.percent(0.16556)).toBe("16.6%");
  });

  it("formats money with a narrow symbol, a true minus and a bare-code fallback", () => {
    expect(format.currency(283900, "USD")).toBe("$283,900.00");
    expect(format.currency(-5, "USD").startsWith("−")).toBe(true);
    expect(format.currency(12.5, "NOT-A-CODE")).toBe("12.50 NOT-A-CODE");
  });

  it("formats dates in UTC and the report time in en-GB UTC", () => {
    expect(format.date("2026-10-05T14:30:00Z")).toBe("Oct 5, 2026");
    expect(format.generatedAt("2026-10-05T14:30:00Z")).toBe("5 Oct 2026, 14:30 UTC");
  });

  it("formats local dates like the batch list", () => {
    const iso = "2026-10-05T12:00:00Z";
    const expected = new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    }).format(new Date(iso));
    expect(format.localDate(iso)).toBe(expected);
  });

  it("is memoised per locale", () => {
    expect(formattersFor("en")).toBe(format);
  });
});

describe("Portuguese formatters", () => {
  const format = formattersFor("pt-BR");

  it("formats counts, decimals and percentages", () => {
    expect(format.count(1234567)).toBe("1.234.567");
    expect(format.decimal(1234.5678)).toBe("1.234,57");
    expect(format.decimal(-5)).toBe("−5");
    expect(format.amount(12480)).toBe("12.480,00");
    expect(format.percent(0.16556)).toBe("16,6%");
  });

  it("formats money with the US$ symbol and a true minus", () => {
    expect(plain(format.currency(283900, "USD"))).toBe("US$ 283.900,00");
    expect(format.currency(-5, "USD").startsWith("−")).toBe(true);
    expect(format.currency(12.5, "NOT-A-CODE")).toBe("12,50 NOT-A-CODE");
  });

  it("formats dates", () => {
    expect(format.date("2026-10-05T14:30:00Z")).toBe("5 de out. de 2026");
    expect(format.generatedAt("2026-10-05T14:30:00Z")).toMatch(/^5 de out\. de 2026.*14:30 UTC$/);
  });
});
