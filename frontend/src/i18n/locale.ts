import { LOCALES } from "./messages";
import type { Locale } from "./messages";

/** The only key the app writes to web storage: a language preference, never a secret. */
export const STORAGE_KEY = "quantis.locale";

function isLocale(value: string | null): value is Locale {
  return value !== null && (LOCALES as readonly string[]).includes(value);
}

/**
 * A valid stored choice wins; otherwise the browser's first language decides: any `pt`
 * primary subtag gives `pt-BR`, anything else English.
 */
export function detectLocale(stored: string | null, languages: readonly string[]): Locale {
  if (isLocale(stored)) {
    return stored;
  }
  const first = languages.at(0);
  if (first === undefined) {
    return "en";
  }
  return first.split("-")[0]?.toLowerCase() === "pt" ? "pt-BR" : "en";
}

/** Null when nothing is stored or storage is unavailable (private mode, blocked storage). */
export function readStoredLocale(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

/** Remembers an explicit choice; a storage failure only means it is not remembered. */
export function storeLocale(locale: Locale): void {
  try {
    localStorage.setItem(STORAGE_KEY, locale);
  } catch {
    // Not remembered; the switch still works for this visit.
  }
}
