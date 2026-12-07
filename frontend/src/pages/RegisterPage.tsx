import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { LanguageSwitch } from "../components/LanguageSwitch";
import { TextField } from "../components/TextField";
import { buttonClass, LINK } from "../components/ui/controls";
import { useAuth } from "../context/AuthContext";
import { ApiError, registerUser } from "../services/authApi";
import { describeError } from "../services/describeError";
import {
  PASSWORD_RULES_HINT,
  fieldErrorsFromDetail,
  normalizeEmail,
  validateRegistration,
} from "../validation/auth";
import type { FieldErrors } from "../validation/auth";

const UNKNOWN_FIELD_ERROR = "Check the details you entered and try again.";

export function RegisterPage() {
  const { session } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  if (session !== null) {
    return <Navigate to="/workspace" replace />;
  }

  function showFieldErrors(errors: FieldErrors) {
    setFieldErrors(errors);
    (errors.email !== undefined ? emailRef : passwordRef).current?.focus();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) {
      return;
    }
    setFormError(null);
    const errors = validateRegistration(email, password);
    if (errors.email !== undefined || errors.password !== undefined) {
      showFieldErrors(errors);
      return;
    }
    setFieldErrors({});

    const registeredEmail = normalizeEmail(email);
    setPending(true);
    try {
      await registerUser({ email: registeredEmail, password });
    } catch (caught) {
      setPending(false);
      if (caught instanceof ApiError && caught.errorCode === "AUTH_EMAIL_ALREADY_EXISTS") {
        showFieldErrors({ email: caught.message });
        return;
      }
      if (caught instanceof ApiError && caught.status === 422) {
        const serverErrors = fieldErrorsFromDetail(caught.message);
        if (serverErrors.email !== undefined || serverErrors.password !== undefined) {
          showFieldErrors(serverErrors);
        } else {
          setFormError(UNKNOWN_FIELD_ERROR);
        }
        return;
      }
      setFormError(describeError(caught));
      return;
    }
    // Registration issues no tokens: the user signs in next, with the e-mail already filled in.
    void navigate("/", { state: { registeredEmail } });
  }

  return (
    <main className="mx-auto max-w-md px-4 py-10 sm:px-6 md:py-16">
      <div className="flex items-center justify-between gap-4">
        <Link
          to="/"
          className="font-display text-h3 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
        >
          Quantis Cloud
        </Link>
        <LanguageSwitch />
      </div>
      <h1 className="mt-12 font-display text-figure font-semibold tracking-[-0.01em] text-balance">
        Create your account
      </h1>
      <p className="mt-4 text-prose text-ink-2">
        Keep your audits across sessions. Prefer to look around first? The{" "}
        <Link to="/" className={LINK}>
          1-click demo
        </Link>{" "}
        needs no account.
      </p>
      <form
        noValidate
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
        className="mt-8 space-y-5 rounded-lg border border-rule bg-surface p-4 md:p-6"
      >
        <TextField
          ref={emailRef}
          id="register-email"
          label="Email"
          type="email"
          autoComplete="email"
          value={email}
          onChange={setEmail}
          error={fieldErrors.email}
        />
        <TextField
          ref={passwordRef}
          id="register-password"
          label="Password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={setPassword}
          hint={PASSWORD_RULES_HINT}
          error={fieldErrors.password}
        />
        <button
          type="submit"
          // aria-disabled instead of `disabled` keeps keyboard focus on the button.
          aria-disabled={pending}
          aria-busy={pending}
          className={buttonClass({ variant: "primary" })}
        >
          {pending ? "Creating account…" : "Create account"}
        </button>
        {formError !== null && (
          <p role="alert" className="font-medium text-error">
            {formError}
          </p>
        )}
      </form>
      <p className="mt-8 text-ui text-ink-2">
        Already have an account?{" "}
        <Link to="/" className={LINK}>
          Sign in
        </Link>
      </p>
    </main>
  );
}
