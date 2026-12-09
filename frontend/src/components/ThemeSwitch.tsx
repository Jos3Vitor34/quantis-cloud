import { useTheme } from "../hooks/useTheme";
import type { ThemePreference } from "../hooks/useTheme";
import { useI18n } from "../i18n/I18nProvider";

const OPTION =
  "inline-flex items-center justify-center px-2 py-1.5 text-ink-2 hover:bg-sunken/70 hover:text-pen active:scale-95 aria-pressed:bg-pen-tint aria-pressed:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen transition-[color,background-color,transform] duration-150 ease-out motion-reduce:transition-none";

function ThemeGlyph({ kind }: { kind: ThemePreference }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="shrink-0"
    >
      {kind === "light" && (
        <>
          <circle cx="8" cy="8" r="3" />
          <path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M12.6 3.4l-1.1 1.1M4.5 11.5l-1.1 1.1" />
        </>
      )}
      {kind === "dark" && <path d="M12.5 9.8A4.8 4.8 0 0 1 6.2 3.5a5 5 0 1 0 6.3 6.3Z" />}
      {kind === "system" && (
        <>
          <circle cx="8" cy="8" r="5.5" />
          <path d="M8 2.5a5.5 5.5 0 0 1 0 11Z" fill="currentColor" stroke="none" />
        </>
      )}
    </svg>
  );
}

/**
 * Editorial segmented control for Light / Dark (Night Ledger) / System theme preference.
 * Matches LanguageSwitch's 1px hairline grammar and keeps zero shadows or glow.
 */
export function ThemeSwitch({ className = "" }: { className?: string }) {
  const { theme, setTheme } = useTheme();
  const { t } = useI18n();
  const options: { value: ThemePreference; label: string }[] = [
    { value: "light", label: t.theme.light },
    { value: "dark", label: t.theme.dark },
    { value: "system", label: t.theme.system },
  ];

  return (
    <div
      role="group"
      aria-label={t.theme.groupLabel}
      className={`inline-flex shrink-0 divide-x divide-rule-strong overflow-hidden rounded-md border border-rule-strong bg-surface shadow-control ${className}`}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          title={option.label}
          aria-label={option.label}
          aria-pressed={theme === option.value}
          onClick={() => {
            setTheme(option.value);
          }}
          className={OPTION}
        >
          <ThemeGlyph kind={option.value} />
        </button>
      ))}
    </div>
  );
}
