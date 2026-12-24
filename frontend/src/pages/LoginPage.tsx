import { useState } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { AuthModal } from "../components/AuthModal";
import type { AuthModalMode } from "../components/AuthModal";
import { LanguageSwitch } from "../components/LanguageSwitch";
import { ThemeSwitch } from "../components/ThemeSwitch";
import { JudgementChip } from "../components/ui/Badges";
import { Button } from "../components/ui/Button";
import { Cell, DataTable, HeaderCell, Row } from "../components/ui/DataTable";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import { describeError } from "../services/describeError";

const GITHUB_REPO_URL = "https://github.com/Jos3Vitor34/quantis-cloud";

/** E-mail handed over by the registration page so the new account can sign in right away. */
function registeredEmailFrom(state: unknown): string | null {
  if (typeof state === "object" && state !== null && "registeredEmail" in state) {
    return typeof state.registeredEmail === "string" ? state.registeredEmail : null;
  }
  return null;
}

/** True when navigation state or query string indicates sign-in is required or an auth error occurred. */
function shouldAutoOpenAuth(state: unknown, search: string): boolean {
  if (typeof state === "object" && state !== null) {
    if ("registeredEmail" in state && typeof state.registeredEmail === "string") {
      return true;
    }
    if ("requireAuth" in state && state.requireAuth === true) {
      return true;
    }
    if ("authError" in state && state.authError !== undefined && state.authError !== null) {
      return true;
    }
  }
  const params = new URLSearchParams(search);
  return params.has("auth") || params.has("error");
}

const LEDGER_ROWS = [
  { entry: "4411", vendor: "Northwind Supplies", amount: 12480, flagged: false },
  { entry: "4412", vendor: "Harbor Freight Co.", amount: 3206.5, flagged: false },
  { entry: "4413", vendor: "Northwind Supplies", amount: 12480, flagged: true },
  { entry: "4414", vendor: "Alder & Finch LLP", amount: 9750, flagged: false },
];

function GitHubGlyph() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      width="15"
      height="15"
      fill="currentColor"
      className="shrink-0"
    >
      <path d="M8 0C3.58 0 0 3.58 0 8a8 8 0 0 0 5.47 7.59c.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.65 7.65 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
    </svg>
  );
}

/** A static sample of what an audit surfaces: one entry that repeats an earlier one. */
function LedgerPreview() {
  const { t, format } = useI18n();
  return (
    <div
      role="img"
      aria-label={t.login.previewLabel}
      className="animate-fade-up overflow-hidden rounded-lg border border-rule bg-surface shadow-panel-hover transition-[border-color,box-shadow] duration-200 [animation-delay:160ms] hover:border-rule-strong motion-reduce:animate-none motion-reduce:transition-none"
    >
      <div
        aria-hidden="true"
        className="flex items-center justify-between border-b border-rule bg-sunken/70 px-3 py-2"
      >
        <div className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-rule-strong" />
          <span className="h-2 w-2 rounded-full bg-rule-strong" />
          <span className="h-2 w-2 rounded-full bg-rule-strong" />
        </div>
        <span className="text-caption font-medium text-ink-3">{t.login.previewCaption}</span>
      </div>
      <DataTable caption={t.login.previewCaption}>
        <thead>
          <tr>
            <HeaderCell>{t.login.previewEntry}</HeaderCell>
            <HeaderCell>{t.login.previewVendor}</HeaderCell>
            <HeaderCell numeric>{t.login.previewAmount}</HeaderCell>
          </tr>
        </thead>
        <tbody>
          {LEDGER_ROWS.map((row) => (
            <Row
              key={row.entry}
              className={
                row.flagged
                  ? "animate-scan-row bg-flag text-on-flag motion-reduce:animate-none"
                  : "transition-colors duration-150 hover:bg-sunken/60"
              }
            >
              <Cell className="tabular-nums">{row.entry}</Cell>
              <Cell>{row.vendor}</Cell>
              <Cell numeric>{format.amount(row.amount)}</Cell>
            </Row>
          ))}
          <tr className="animate-scan-row bg-flag text-on-flag motion-reduce:animate-none">
            <td colSpan={3} className="px-3 pb-2.5 text-label font-medium">
              <JudgementChip rank={3} className="mr-2">
                {t.login.previewSeverity}
              </JudgementChip>
              {t.login.previewFinding}
            </td>
          </tr>
        </tbody>
      </DataTable>
    </div>
  );
}

export function LoginPage() {
  const { session, sessionEnd, startDemoSession } = useAuth();
  const { t } = useI18n();
  const location = useLocation();
  const routeRegisteredEmail = registeredEmailFrom(location.state);
  const autoOpen = shouldAutoOpenAuth(location.state, location.search);

  const [modalRegisteredEmail, setModalRegisteredEmail] = useState<string | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [dismissedLocationKey, setDismissedLocationKey] = useState<string | null>(null);
  const [authMode, setAuthMode] = useState<AuthModalMode>("signin");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const registeredEmail = modalRegisteredEmail ?? routeRegisteredEmail;
  const isAuthModalOpen = authModalOpen || (autoOpen && dismissedLocationKey !== location.key);

  if (session !== null) {
    return <Navigate to="/workspace" replace />;
  }

  async function handleStartDemo() {
    if (pending) {
      return;
    }
    setPending(true);
    setError(null);
    try {
      await startDemoSession();
    } catch (caught) {
      setError(caught);
      setPending(false);
    }
  }

  const pillars = [
    {
      title: t.login.pillarDuplicatesTitle,
      description: t.login.pillarDuplicatesDesc,
    },
    {
      title: t.login.pillarBenfordTitle,
      description: t.login.pillarBenfordDesc,
    },
    {
      title: t.login.pillarAiTitle,
      description: t.login.pillarAiDesc,
    },
  ];

  return (
    <div className="hero-ambient flex min-h-dvh flex-col">
      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col px-4 py-5 sm:px-6 lg:py-6">
        <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <p className="font-display text-h3 font-semibold text-ink">Quantis Cloud</p>
          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <a
              href={GITHUB_REPO_URL}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={t.login.githubAriaLabel}
              className="inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-ui font-medium text-ink-2 transition-colors duration-150 hover:bg-sunken/70 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen motion-reduce:transition-none"
            >
              <GitHubGlyph />
              <span>GitHub</span>
            </a>
            <ThemeSwitch />
            <LanguageSwitch />
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setAuthMode("signin");
                setAuthModalOpen(true);
              }}
            >
              {t.login.signIn}
            </Button>
          </div>
        </header>

        <main className="my-auto grid gap-8 py-6 lg:grid-cols-[1.08fr_1fr] lg:items-start lg:gap-12 lg:py-8">
          <section className="min-w-0 animate-fade-up motion-reduce:animate-none">
            <h1 className="font-display text-figure font-semibold tracking-[-0.01em] text-balance md:text-display">
              {t.login.headline}
            </h1>
            <p className="mt-4 max-w-[54ch] text-prose text-ink-2">{t.login.intro}</p>
            {sessionEnd === "demo_ended" && (
              <p
                role="alert"
                className="mt-6 max-w-[54ch] rounded-md border border-rule bg-sunken px-3 py-2 text-ui"
              >
                {t.login.sessionEnd.demo_ended}
              </p>
            )}
            <div className="mt-7">
              <Button
                variant="primary"
                size="lg"
                onClick={() => {
                  void handleStartDemo();
                }}
                // aria-disabled instead of `disabled` keeps keyboard focus on the button.
                aria-disabled={pending}
                aria-busy={pending}
              >
                {pending ? t.login.startingDemo : t.login.startDemo}
              </Button>
              <p className="mt-2.5 text-caption font-medium text-ink-3">{t.login.demoCaption}</p>
            </div>
            {error !== null && (
              <p role="alert" className="mt-4 max-w-[54ch] text-ui font-medium text-error">
                {describeError(error, t)}
              </p>
            )}
          </section>
          <div className="min-w-0">
            <LedgerPreview />
          </div>
        </main>

        <footer
          aria-label={t.login.pillarsLabel}
          className="mt-auto border-t border-rule pt-4 pb-4 lg:pb-1"
        >
          <ul className="grid grid-cols-1 gap-4 md:grid-cols-3 md:gap-6">
            {pillars.map((pillar) => (
              <li key={pillar.title} className="min-w-0">
                <h2 className="text-ui font-semibold text-ink">{pillar.title}</h2>
                <p className="mt-0.5 text-caption text-ink-2">{pillar.description}</p>
              </li>
            ))}
          </ul>
        </footer>
      </div>

      <AuthModal
        open={isAuthModalOpen}
        mode={authMode}
        onModeChange={setAuthMode}
        onClose={() => {
          setAuthModalOpen(false);
          setDismissedLocationKey(location.key);
        }}
        registeredEmail={registeredEmail}
        onRegistered={(email) => {
          setModalRegisteredEmail(email);
          setAuthMode("signin");
        }}
      />
    </div>
  );
}
