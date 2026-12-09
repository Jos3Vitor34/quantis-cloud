import { useI18n } from "../i18n/I18nProvider";
import type { Locale } from "../i18n/messages";

const OPTION =
  "px-2.5 py-1 text-label font-medium text-ink-2 hover:bg-sunken/70 hover:text-pen active:scale-95 aria-pressed:bg-pen-tint aria-pressed:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen transition-[color,background-color,transform] duration-150 ease-out motion-reduce:transition-none";

/**
 * EN / PT segmented control. Each option names its language in that language, so a visitor
 * who cannot read the current one still finds their own.
 */
export function LanguageSwitch({ className = "" }: { className?: string }) {
  const { locale, setLocale, t } = useI18n();
  const options: { locale: Locale; short: string; name: string }[] = [
    { locale: "en", short: t.language.englishShort, name: t.language.english },
    { locale: "pt-BR", short: t.language.portugueseShort, name: t.language.portuguese },
  ];

  return (
    <div
      role="group"
      aria-label={t.language.groupLabel}
      className={`inline-flex shrink-0 divide-x divide-rule-strong overflow-hidden rounded-md border border-rule-strong bg-surface shadow-control ${className}`}
    >
      {options.map((option) => (
        <button
          key={option.locale}
          type="button"
          lang={option.locale}
          aria-label={option.name}
          aria-pressed={locale === option.locale}
          onClick={() => {
            setLocale(option.locale);
          }}
          className={OPTION}
        >
          {option.short}
        </button>
      ))}
    </div>
  );
}
