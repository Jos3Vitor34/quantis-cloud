import { en } from "./en";
import { ptBR } from "./ptBR";

export type Locale = "en" | "pt-BR";

/** Every dictionary has the English one's shape, so a missing translation fails `tsc`. */
export type Messages = typeof en;

export const LOCALES: readonly Locale[] = ["en", "pt-BR"];

export const MESSAGES: Record<Locale, Messages> = { en, "pt-BR": ptBR };
