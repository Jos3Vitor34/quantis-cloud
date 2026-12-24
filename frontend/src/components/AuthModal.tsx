import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";

import { TextField } from "./TextField";
import { Button } from "./ui/Button";
import { LINK } from "./ui/controls";
import { cx } from "./ui/cx";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import { ApiError, registerUser } from "../services/authApi";
import { describeError } from "../services/describeError";
import {
  fieldErrorsFromDetail,
  fieldMessageText,
  normalizeEmail,
  validateRegistration,
  validateSignIn,
} from "../validation/auth";
import type { FieldErrors } from "../validation/auth";

export type AuthModalMode = "signin" | "register";

export interface AuthModalProps {
  open: boolean;
  mode: AuthModalMode;
  onModeChange: (mode: AuthModalMode) => void;
  onClose: () => void;
  registeredEmail: string | null;
  onRegistered: (email: string) => void;
}

type RegisterFormError = { api: unknown } | "unknown-field";

function CloseGlyph() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      className="shrink-0"
    >
      <path d="M4 4l8 8M12 4l-8 8" />
    </svg>
  );
}

function SignInForm({
  initialEmail,
  onSwitchToRegister,
}: {
  initialEmail: string;
  onSwitchToRegister: () => void;
}) {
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
    <>
      <form
        noValidate
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
        className="mt-4 space-y-4"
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
        <Button
          type="submit"
          variant="primary"
          block
          // aria-disabled instead of `disabled` keeps keyboard focus on the button.
          aria-disabled={pending}
          aria-busy={pending}
        >
          {pending ? t.login.signingIn : t.login.signIn}
        </Button>
        {formError !== null && (
          <p role="alert" className="text-ui font-medium text-error">
            {describeError(formError, t)}
          </p>
        )}
      </form>
      <p className="mt-5 text-ui text-ink-2">
        {t.login.newHere}{" "}
        <button type="button" onClick={onSwitchToRegister} className={LINK}>
          {t.login.createAccount}
        </button>
      </p>
    </>
  );
}

function RegisterForm({
  onRegistered,
  onSwitchToSignIn,
}: {
  onRegistered: (email: string) => void;
  onSwitchToSignIn: () => void;
}) {
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<RegisterFormError | null>(null);
  const [pending, setPending] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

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

    const normalized = normalizeEmail(email);
    setPending(true);
    try {
      await registerUser({ email: normalized, password });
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
    setPending(false);
    onRegistered(normalized);
  }

  return (
    <>
      <form
        noValidate
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
        className="mt-4 space-y-4"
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
          block
          // aria-disabled instead of `disabled` keeps keyboard focus on the button.
          aria-disabled={pending}
          aria-busy={pending}
        >
          {pending ? t.register.creating : t.register.create}
        </Button>
        {formError !== null && (
          <p role="alert" className="text-ui font-medium text-error">
            {formError === "unknown-field"
              ? t.register.unknownField
              : describeError(formError.api, t)}
          </p>
        )}
      </form>
      <p className="mt-5 text-ui text-ink-2">
        {t.register.haveAccount}{" "}
        <button type="button" onClick={onSwitchToSignIn} className={LINK}>
          {t.register.signIn}
        </button>
      </p>
    </>
  );
}

/**
 * Accessible authentication modal supporting Sign in and Create an account.
 * Closes on Escape, backdrop click, or the close button.
 */
export function AuthModal({
  open,
  mode,
  onModeChange,
  onClose,
  registeredEmail,
  onRegistered,
}: AuthModalProps) {
  const { sessionEnd } = useAuth();
  const { t } = useI18n();
  const titleId = useId();

  useEffect(() => {
    if (!open) {
      return;
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center p-4">
      <div
        aria-hidden="true"
        data-testid="auth-modal-backdrop"
        onClick={onClose}
        className="fixed inset-0 bg-ink/35 backdrop-blur-[2px] transition-opacity duration-200 motion-reduce:transition-none"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative z-10 w-full max-w-md animate-fade-up rounded-lg border border-rule bg-surface p-5 shadow-panel-hover md:p-6 motion-reduce:animate-none"
      >
        <div className="flex items-start justify-between gap-4">
          <h2 id={titleId} className="font-display text-h2 font-semibold text-ink">
            {mode === "signin" ? t.login.signInHeading : t.register.heading}
          </h2>
          <Button
            variant="secondary"
            size="sm"
            aria-label={t.navigation.closeDialog}
            onClick={onClose}
            className="shrink-0 px-2 py-1.5"
          >
            <CloseGlyph />
          </Button>
        </div>

        <div
          role="tablist"
          aria-label={t.login.authModalTabsLabel}
          className="mt-4 grid grid-cols-2 rounded-md border border-rule-strong bg-sunken p-0.5"
        >
          {(
            [
              { id: "signin" as const, label: t.login.signIn },
              { id: "register" as const, label: t.login.createAccount },
            ] as const
          ).map((tab) => {
            const selected = mode === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => {
                  onModeChange(tab.id);
                }}
                className={cx(
                  "rounded px-3 py-1.5 text-ui font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen motion-reduce:transition-none",
                  selected
                    ? "bg-surface text-ink shadow-control"
                    : "text-ink-2 hover:text-ink",
                )}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {mode === "signin" ? (
          <>
            {registeredEmail !== null ? (
              <p role="status" className="mt-4 text-ui font-medium text-clear">
                {t.login.accountCreated}
              </p>
            ) : (
              sessionEnd !== null && (
                <p
                  role="alert"
                  className="mt-4 rounded-md border border-rule bg-sunken px-3 py-2 text-ui"
                >
                  {t.login.sessionEnd[sessionEnd]}
                </p>
              )
            )}
            <SignInForm
              key={registeredEmail ?? ""}
              initialEmail={registeredEmail ?? ""}
              onSwitchToRegister={() => {
                onModeChange("register");
              }}
            />
          </>
        ) : (
          <RegisterForm
            onRegistered={onRegistered}
            onSwitchToSignIn={() => {
              onModeChange("signin");
            }}
          />
        )}
      </div>
    </div>
  );
}
