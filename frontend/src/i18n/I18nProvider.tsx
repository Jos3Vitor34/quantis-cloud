import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { formattersFor } from "./format";
import type { Formatters } from "./format";
import { detectLocale, readStoredLocale, storeLocale } from "./locale";
import { MESSAGES } from "./messages";
import type { Locale, Messages } from "./messages";

export interface I18nValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  t: Messages;
  format: Formatters;
}

// Outside a provider (components rendered alone in tests) everything reads English.
const ENGLISH: I18nValue = {
  locale: "en",
  setLocale: () => undefined,
  t: MESSAGES.en,
  format: formattersFor("en"),
};

const I18nContext = createContext<I18nValue>(ENGLISH);

function initialLocale(): Locale {
  return detectLocale(readStoredLocale(), navigator.languages);
}

/** The visitor's language: stored choice, else the browser's; mirrored on `<html lang>`. */
export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(initialLocale);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  // Only an explicit choice is stored; detection never writes.
  const setLocale = useCallback((next: Locale) => {
    storeLocale(next);
    setLocaleState(next);
  }, []);

  const value = useMemo<I18nValue>(
    () => ({ locale, setLocale, t: MESSAGES[locale], format: formattersFor(locale) }),
    [locale, setLocale],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  return useContext(I18nContext);
}
