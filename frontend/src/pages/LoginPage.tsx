import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";

import { LanguageSwitch } from "../components/LanguageSwitch";
import { TextField } from "../components/TextField";
import { JudgementChip } from "../components/ui/Badges";
import { buttonClass, LINK } from "../components/ui/controls";
import { Cell, DataTable, HeaderCell, Row } from "../components/ui/DataTable";
import { Panel } from "../components/ui/Surface";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import { ApiError } from "../services/authApi";
import { describeError } from "../services/describeError";
import {
  fieldErrorsFromDetail,
  fieldMessageText,
  normalizeEmail,
  validateSignIn,
} from "../validation/auth";
import type { FieldErrors } from "../validation/auth";

/** E-mail handed over by the registration page so the new account can sign in right away. */
function registeredEmailFrom(state: unknown): string | null {
  if (typeof state === "object" && state !== null && "registeredEmail" in state) {
    return typeof state.registeredEmail === "string" ? state.registeredEmail : null;
  }
  return null;
}

const LEDGER_ROWS = [
  { entry: "4411", vendor: "Northwind Supplies", amount: 12480, flagged: false },
  { entry: "4412", vendor: "Harbor Freight Co.", amount: 3206.5, flagged: false },
  { entry: "4413", vendor: "Northwind Supplies", amount: 12480, flagged: true },
  { entry: "4414", vendor: "Alder & Finch LLP", amount: 9750, flagged: false },
];

/** A static sample of what an audit surfaces: one entry that repeats an earlier one. */
function LedgerPreview() {
  const { t, format } = useI18n();
  return (
    <div
      role="img"
      aria-label={t.login.previewLabel}
      className="overflow-hidden rounded-lg border border-rule bg-surface"
    >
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
            <Row key={row.entry} className={row.flagged ? "bg-flag" : undefined}>
              <Cell className="tabular-nums">{row.entry}</Cell>
              <Cell>{row.vendor}</Cell>
              <Cell numeric>{format.amount(row.amount)}</Cell>
            </Row>
          ))}
          <tr className="bg-flag">
            <td colSpan={3} className="px-3 pb-2 text-label font-medium">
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

function SignInForm({ initialEmail }: { initialEmail: string }) {
  const { signIn } = useAuth();
  const { t } = useI18n();
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  // The caught error, worded at render time so it follows a language switch.
  const [formError, setFormError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  function focusFirstInvalid(errors: FieldErrors) {
    (errors.email !== undefined ? emailRef : passwordRef).current?.focus();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) {
      return;
    }
    setFormError(null);
    const errors = validateSignIn(email, password);
    setFieldErrors(errors);
    if (errors.email !== undefined || errors.password !== undefined) {
      focusFirstInvalid(errors);
      return;
    }

    setPending(true);
    try {
      await signIn({ email: normalizeEmail(email), password });
    } catch (caught) {
      setPending(false);
      if (caught instanceof ApiError && caught.status === 422) {
        const serverErrors = fieldErrorsFromDetail(caught.message);
        if (serverErrors.email !== undefined || serverErrors.password !== undefined) {
          setFieldErrors(serverErrors);
          focusFirstInvalid(serverErrors);
          return;
        }
      }
      setFormError(caught);
      if (caught instanceof ApiError && caught.status === 401) {
        // The e-mail stays; a refused password is retyped, not edited.
        setPassword("");
        passwordRef.current?.focus();
      }
    }
  }

  return (
    <form
      noValidate
      onSubmit={(event) => {
        void handleSubmit(event);
      }}
      className="mt-5 max-w-sm space-y-4"
    >
      <TextField
        ref={emailRef}
        id="signin-email"
        label={t.login.email}
        type="email"
        autoComplete="email"
        value={email}
        onChange={setEmail}
        error={fieldErrors.email && fieldMessageText(fieldErrors.email, t)}
      />
      <TextField
        ref={passwordRef}
        id="signin-password"
        label={t.login.password}
        type="password"
        autoComplete="current-password"
        value={password}
        onChange={setPassword}
        error={fieldErrors.password && fieldMessageText(fieldErrors.password, t)}
      />
      <button
        type="submit"
        // aria-disabled instead of `disabled` keeps keyboard focus on the button.
        aria-disabled={pending}
        aria-busy={pending}
        // The demo button is this page's one filled action; signing in is outlined.
        className={buttonClass({ variant: "secondary" })}
      >
        {pending ? t.login.signingIn : t.login.signIn}
      </button>
      {formError !== null && (
        <p role="alert" className="font-medium text-error">
          {describeError(formError, t)}
        </p>
      )}
    </form>
  );
}

export function LoginPage() {
  const { session, startDemoSession } = useAuth();
  const { t } = useI18n();
  const location = useLocation();
  const registeredEmail = registeredEmailFrom(location.state);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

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

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6 md:py-16">
      <div className="flex items-center justify-between gap-4">
        <p className="font-display text-h3 font-semibold">Quantis Cloud</p>
        <LanguageSwitch />
      </div>
      <div className="mt-12 grid gap-12 md:mt-20 md:grid-cols-[1.1fr_1fr] md:items-start">
        <section>
          <h1 className="font-display text-figure font-semibold tracking-[-0.01em] text-balance md:text-display">
            {t.login.headline}
          </h1>
          <p className="mt-5 max-w-[60ch] text-prose text-ink-2">{t.login.intro}</p>
          <button
            type="button"
            onClick={() => {
              void handleStartDemo();
            }}
            // aria-disabled instead of `disabled` keeps keyboard focus on the button.
            aria-disabled={pending}
            aria-busy={pending}
            className={`mt-8 ${buttonClass({ variant: "primary", size: "lg" })}`}
          >
            {pending ? t.login.startingDemo : t.login.startDemo}
          </button>
          {error !== null && (
            <p role="alert" className="mt-4 max-w-[60ch] font-medium text-error">
              {describeError(error, t)}
            </p>
          )}
          <Panel as="div" className="mt-12">
            <h2 className="font-display text-h2 font-semibold">{t.login.signInHeading}</h2>
            {registeredEmail !== null && (
              <p role="status" className="mt-3 max-w-[60ch] font-medium">
                {t.login.accountCreated}
              </p>
            )}
            <SignInForm initialEmail={registeredEmail ?? ""} />
            <p className="mt-6 text-ui text-ink-2">
              {t.login.newHere}{" "}
              <Link to="/register" className={LINK}>
                {t.login.createAccount}
              </Link>
            </p>
          </Panel>
        </section>
        <LedgerPreview />
      </div>
    </main>
  );
}
