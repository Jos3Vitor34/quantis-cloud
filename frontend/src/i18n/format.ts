import type { Locale } from "./messages";

/** Locale-aware figures and dates; every figure prints a true minus sign (U+2212). */
export interface Formatters {
  count(value: number): string;
  /** At most two fraction digits. */
  decimal(value: number): string;
  /** Exactly two fraction digits, no currency (the sign-in page's sample ledger). */
  amount(value: number): string;
  /** A ratio (0.301) as a one-decimal percentage. */
  percent(ratio: number): string;
  /** An amount in an ISO currency; a code Intl rejects is written after the amount. */
  currency(amount: number, code: string): string;
  /** A calendar date in UTC (audit list, audit detail). */
  date(iso: string): string;
  /** A calendar date in the visitor's time zone (batch list). */
  localDate(iso: string): string;
  /** The executive report's generation time, in UTC, with the UTC marker. */
  generatedAt(iso: string): string;
}

/** Figures print a true minus sign (U+2212), which lines up with the plus and the digits. */
export function withTrueMinus(formatted: string): string {
  return formatted.replace(/^-/, "−");
}

const DATE_OPTIONS: Intl.DateTimeFormatOptions = {
  month: "short",
  day: "numeric",
  year: "numeric",
};

const GENERATED_AT_OPTIONS: Intl.DateTimeFormatOptions = {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
};

function build(locale: Locale): Formatters {
  // English keeps the exact output the interface had before translation: en-US figures and
  // dates, and the report's en-GB time.
  const tag = locale === "en" ? "en-US" : "pt-BR";
  const integer = new Intl.NumberFormat(tag);
  const decimal = new Intl.NumberFormat(tag, { maximumFractionDigits: 2 });
  const oneDecimal = new Intl.NumberFormat(tag, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  const twoDecimals = new Intl.NumberFormat(tag, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const utcDate = new Intl.DateTimeFormat(tag, { ...DATE_OPTIONS, timeZone: "UTC" });
  const localDate = new Intl.DateTimeFormat(tag, DATE_OPTIONS);
  const generatedAt = new Intl.DateTimeFormat(
    locale === "en" ? "en-GB" : "pt-BR",
    GENERATED_AT_OPTIONS,
  );
  // "$" is ambiguous in Portuguese (the real is "R$"), so pt-BR shows "US$".
  const currencyDisplay = locale === "en" ? "narrowSymbol" : "symbol";

  return {
    count: (value) => integer.format(value),
    decimal: (value) => withTrueMinus(decimal.format(value)),
    amount: (value) => withTrueMinus(twoDecimals.format(value)),
    percent: (ratio) =>
      locale === "en" ? `${(ratio * 100).toFixed(1)}%` : `${oneDecimal.format(ratio * 100)}%`,
    currency: (amount, code) => {
      try {
        return withTrueMinus(
          new Intl.NumberFormat(tag, { style: "currency", currency: code, currencyDisplay }).format(
            amount,
          ),
        );
      } catch {
        return `${withTrueMinus(twoDecimals.format(amount))} ${code}`;
      }
    },
    date: (iso) => utcDate.format(new Date(iso)),
    localDate: (iso) => localDate.format(new Date(iso)),
    generatedAt: (iso) => `${generatedAt.format(new Date(iso))} UTC`,
  };
}

const cache = new Map<Locale, Formatters>();

export function formattersFor(locale: Locale): Formatters {
  let formatters = cache.get(locale);
  if (formatters === undefined) {
    formatters = build(locale);
    cache.set(locale, formatters);
  }
  return formatters;
}
