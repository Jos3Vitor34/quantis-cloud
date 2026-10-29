import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";

import { TextField } from "../components/TextField";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../services/authApi";
import { describeError } from "../services/describeError";
import { fieldErrorsFromDetail, normalizeEmail, validateSignIn } from "../validation/auth";
import type { FieldErrors } from "../validation/auth";

/** E-mail handed over by the registration page so the new account can sign in right away. */
function registeredEmailFrom(state: unknown): string | null {
  if (typeof state === "object" && state !== null && "registeredEmail" in state) {
    return typeof state.registeredEmail === "string" ? state.registeredEmail : null;
  }
  return null;
}

const LEDGER_ROWS = [
  { entry: "4411", vendor: "Northwind Supplies", amount: "12,480.00", flagged: false },
  { entry: "4412", vendor: "Harbor Freight Co.", amount: "3,206.50", flagged: false },
  { entry: "4413", vendor: "Northwind Supplies", amount: "12,480.00", flagged: true },
  { entry: "4414", vendor: "Alder & Finch LLP", amount: "9,750.00", flagged: false },
];

/** A static sample of what an audit surfaces: one entry that repeats an earlier one. */
function LedgerPreview() {
  return (
    <div
      role="img"
      aria-label="Sample ledger in which entry 4413 is flagged as a possible duplicate of entry 4411"
      className="border border-rule bg-white/60 text-sm tabular-nums"
    >
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-ink/40 text-left font-medium">
            <th className="px-4 py-2 font-medium">Entry</th>
            <th className="px-4 py-2 font-medium">Vendor</th>
            <th className="px-4 py-2 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {LEDGER_ROWS.map((row) => (
            <tr
              key={row.entry}
              className={row.flagged ? "bg-flag" : "border-b border-rule last:border-b-0"}
            >
              <td className="px-4 py-2">{row.entry}</td>
              <td className="px-4 py-2">{row.vendor}</td>
              <td className="px-4 py-2 text-right">{row.amount}</td>
            </tr>
          ))}
          <tr className="bg-flag text-xs">
            <td colSpan={3} className="px-4 pb-2 font-medium">
              Possible duplicate of entry 4411
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function SignInForm({ initialEmail }: { initialEmail: string }) {
  const { signIn } = useAuth();
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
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
      setFormError(describeError(caught));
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
      className="mt-6 max-w-sm space-y-4"
    >
      <TextField
        ref={emailRef}
        id="signin-email"
        label="Email"
        type="email"
        autoComplete="email"
        value={email}
        onChange={setEmail}
        error={fieldErrors.email}
      />
      <TextField
        ref={passwordRef}
        id="signin-password"
        label="Password"
        type="password"
        autoComplete="current-password"
        value={password}
        onChange={setPassword}
        error={fieldErrors.password}
      />
      <button
        type="submit"
        // aria-disabled instead of `disabled` keeps keyboard focus on the button.
        aria-disabled={pending}
        aria-busy={pending}
        className="rounded-md border-2 border-ink px-6 py-2.5 text-base font-medium hover:bg-ink hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70"
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
      {formError !== null && (
        <p role="alert" className="font-medium text-error">
          {formError}
        </p>
      )}
    </form>
  );
}

export function LoginPage() {
  const { session, startDemoSession } = useAuth();
  const location = useLocation();
  const registeredEmail = registeredEmailFrom(location.state);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      setError(describeError(caught));
      setPending(false);
    }
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6 md:py-16">
      <p className="font-display text-xl font-semibold">Quantis Cloud</p>
      <div className="mt-12 grid gap-12 md:mt-20 md:grid-cols-[1.1fr_1fr] md:items-start">
        <section>
          <h1 className="font-display text-4xl leading-tight font-semibold text-balance md:text-5xl">
            Find the entry that doesn&rsquo;t add up.
          </h1>
          <p className="mt-5 max-w-[60ch] text-lg leading-relaxed">
            Quantis Cloud checks spreadsheets for duplicates, outliers and other anomalies. Open a
            prefilled workspace with one click. No account needed, and the session ends after 1
            hour.
          </p>
          <button
            type="button"
            onClick={() => {
              void handleStartDemo();
            }}
            // aria-disabled instead of `disabled` keeps keyboard focus on the button.
            aria-disabled={pending}
            aria-busy={pending}
            className="mt-8 rounded-md bg-pen px-6 py-3 text-base font-medium text-white hover:bg-pen-deep focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70"
          >
            {pending ? "Starting demo…" : "Start the 1-click recruiter demo"}
          </button>
          {error !== null && (
            <p role="alert" className="mt-4 max-w-[60ch] font-medium text-error">
              {error}
            </p>
          )}
          <div className="mt-12 border-t border-rule pt-8">
            <h2 className="font-display text-2xl font-semibold">Sign in to your account</h2>
            {registeredEmail !== null && (
              <p role="status" className="mt-3 max-w-[60ch] font-medium">
                Account created. Sign in to continue.
              </p>
            )}
            <SignInForm initialEmail={registeredEmail ?? ""} />
            <p className="mt-6">
              New here?{" "}
              <Link
                to="/register"
                className="font-medium underline underline-offset-4 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
              >
                Create an account
              </Link>
            </p>
          </div>
        </section>
        <LedgerPreview />
      </div>
    </main>
  );
}
