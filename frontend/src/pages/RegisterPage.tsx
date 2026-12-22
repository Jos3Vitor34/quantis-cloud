import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { LanguageSwitch } from "../components/LanguageSwitch";
import { TextField } from "../components/TextField";
import { ThemeSwitch } from "../components/ThemeSwitch";
import { Button } from "../components/ui/Button";
import { LINK } from "../components/ui/controls";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import { ApiError, registerUser } from "../services/authApi";
import { describeError } from "../services/describeError";
import {
  fieldErrorsFromDetail,
  fieldMessageText,
  normalizeEmail,
  validateRegistration,
} from "../validation/auth";
import type { FieldErrors } from "../validation/auth";

/** Kept as data and worded at render time, so it follows a language switch. */
type FormError = { api: unknown } | "unknown-field";

export function RegisterPage() {
  const { session } = useAuth();
  const navigate = useNavigate();
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<FormError | null>(null);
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
        showFieldErrors({ email: { server: caught.message, code: "AUTH_EMAIL_ALREADY_EXISTS" } });
        return;
      }
      if (caught instanceof ApiError && caught.status === 422) {
        const serverErrors = fieldErrorsFromDetail(caught.message);
        if (serverErrors.email !== undefined || serverErrors.password !== undefined) {
          showFieldErrors(serverErrors);
        } else {
          setFormError("unknown-field");
        }
        return;
      }
      setFormError({ api: caught });
      return;
    }
    // Registration issues no tokens: the user signs in next, with the e-mail already filled in.
    void navigate("/", { state: { registeredEmail } });
  }

  return (
    <div className="hero-ambient min-h-screen">
      <main className="mx-auto max-w-md px-4 py-10 sm:px-6 md:py-16">
        <div className="flex items-center justify-between gap-4">
          <Link
            to="/"
            className="font-display text-h3 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
          >
            Quantis Cloud
          </Link>
          <div className="flex items-center gap-2">
            <ThemeSwitch />
            <LanguageSwitch />
          </div>
        </div>
        <div className="animate-fade-up motion-reduce:animate-none">
          <h1 className="mt-12 font-display text-figure font-semibold tracking-[-0.01em] text-balance">
            {t.register.heading}
          </h1>
          <p className="mt-4 text-prose text-ink-2">
            {t.register.introBefore}{" "}
            <Link to="/" className={LINK}>
              {t.register.demoLink}
            </Link>{" "}
            {t.register.introAfter}
          </p>
        </div>
        <form
          noValidate
          onSubmit={(event) => {
            void handleSubmit(event);
          }}
          className="mt-8 animate-fade-up space-y-5 rounded-lg border border-rule bg-surface p-4 shadow-panel [animation-delay:100ms] md:p-6 motion-reduce:animate-none"
        >
          <TextField
            ref={emailRef}
            id="register-email"
            label={t.login.email}
            type="email"
            autoComplete="email"
            value={email}
            onChange={setEmail}
            error={fieldErrors.email && fieldMessageText(fieldErrors.email, t)}
          />
          <TextField
            ref={passwordRef}
            id="register-password"
            label={t.login.password}
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={setPassword}
            hint={t.validation.passwordRules}
            error={fieldErrors.password && fieldMessageText(fieldErrors.password, t)}
          />
          <p id="register-retention" className="text-ui text-ink-2">
            {t.register.retention}
          </p>
          <Button
            type="submit"
            variant="primary"
            aria-describedby="register-retention"
            // aria-disabled instead of `disabled` keeps keyboard focus on the button.
            aria-disabled={pending}
            aria-busy={pending}
          >
            {pending ? t.register.creating : t.register.create}
          </Button>
          {formError !== null && (
            <p role="alert" className="font-medium text-error">
              {formError === "unknown-field"
                ? t.register.unknownField
                : describeError(formError.api, t)}
            </p>
          )}
        </form>
        <p className="mt-8 text-ui text-ink-2">
          {t.register.haveAccount}{" "}
          <Link to="/" className={LINK}>
            {t.register.signIn}
          </Link>
        </p>
      </main>
    </div>
  );
}
