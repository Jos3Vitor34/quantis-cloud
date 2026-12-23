import { useId, useRef, useState } from "react";
import type { FormEvent } from "react";

import { TextField } from "./TextField";
import { Button } from "./ui/Button";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import { ApiError } from "../services/authApi";
import { describeError } from "../services/describeError";
import {
  fieldMessageText,
  passwordChangeErrorsFromDetail,
  validatePasswordChange,
} from "../validation/auth";
import type { PasswordChangeErrors } from "../validation/auth";

function ChangePasswordForm() {
  const { session, changePassword } = useAuth();
  const { t } = useI18n();
  const headingId = useId();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [fieldErrors, setFieldErrors] = useState<PasswordChangeErrors>({});
  // The caught error, worded at render time so it follows a language switch.
  const [formError, setFormError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [changed, setChanged] = useState(false);
  const currentRef = useRef<HTMLInputElement>(null);
  const newRef = useRef<HTMLInputElement>(null);
  const confirmationRef = useRef<HTMLInputElement>(null);

  /** Shows the errors and focuses the first field that has one; false when there is none. */
  function showFieldErrors(errors: PasswordChangeErrors): boolean {
    setFieldErrors(errors);
    const first =
      (errors.currentPassword && currentRef) ??
      (errors.newPassword && newRef) ??
      (errors.confirmation && confirmationRef);
    first?.current?.focus();
    return first !== undefined;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) {
      return;
    }
    setFormError(null);
    setChanged(false);
    if (showFieldErrors(validatePasswordChange(currentPassword, newPassword, confirmation))) {
      return;
    }

    setPending(true);
    try {
      await changePassword({ current_password: currentPassword, new_password: newPassword });
    } catch (caught) {
      if (caught instanceof ApiError && caught.errorCode === "AUTH_INVALID_CREDENTIALS") {
        // The new password stays; a refused one is retyped, not edited.
        setCurrentPassword("");
        showFieldErrors({ currentPassword: { key: "currentPasswordIncorrect" } });
      } else if (
        !(caught instanceof ApiError && caught.status === 422) ||
        !showFieldErrors(passwordChangeErrorsFromDetail(caught.message))
      ) {
        setFormError(caught);
      }
      return;
    } finally {
      setPending(false);
    }
    setCurrentPassword("");
    setNewPassword("");
    setConfirmation("");
    setChanged(true);
  }

  return (
    <form
      noValidate
      aria-labelledby={headingId}
      onSubmit={(event) => {
        void handleSubmit(event);
      }}
      className="pt-4 pb-6"
    >
      <h3 id={headingId} className="font-display text-h3 font-semibold">
        {t.accountSecurity.changeHeading}
      </h3>
      <p className="mt-1 text-ui text-ink-2">{t.accountSecurity.changeIntro}</p>
      {/* Tells a password manager which saved account to update. */}
      <input
        type="text"
        name="username"
        autoComplete="username"
        value={session?.user.email ?? ""}
        readOnly
        hidden
      />
      <div className="mt-4 space-y-4">
        <TextField
          ref={currentRef}
          id="security-current-password"
          label={t.accountSecurity.currentPassword}
          type="password"
          autoComplete="current-password"
          value={currentPassword}
          onChange={setCurrentPassword}
          error={fieldErrors.currentPassword && fieldMessageText(fieldErrors.currentPassword, t)}
        />
        <TextField
          ref={newRef}
          id="security-new-password"
          label={t.accountSecurity.newPassword}
          type="password"
          autoComplete="new-password"
          value={newPassword}
          onChange={setNewPassword}
          hint={t.validation.passwordRules}
          error={fieldErrors.newPassword && fieldMessageText(fieldErrors.newPassword, t)}
        />
        <TextField
          ref={confirmationRef}
          id="security-confirm-password"
          label={t.accountSecurity.confirmPassword}
          type="password"
          autoComplete="new-password"
          value={confirmation}
          onChange={setConfirmation}
          error={fieldErrors.confirmation && fieldMessageText(fieldErrors.confirmation, t)}
        />
        <Button
          type="submit"
          variant="primary"
          block
          // aria-disabled instead of `disabled` keeps keyboard focus on the button.
          aria-disabled={pending}
          aria-busy={pending}
        >
          {pending ? t.accountSecurity.changing : t.accountSecurity.change}
        </Button>
        {changed && (
          <p
            role="status"
            className="rounded-md border border-clear/30 bg-clear-tint px-3 py-2 text-ui font-medium text-clear"
          >
            {t.accountSecurity.changed}
          </p>
        )}
        {formError !== null && (
          <p role="alert" className="text-ui font-medium text-error">
            {describeError(formError, t)}
          </p>
        )}
      </div>
    </form>
  );
}

function SignOutEverywhere({ onSignOutAll }: { onSignOutAll: () => Promise<void> }) {
  const { t } = useI18n();
  const headingId = useId();
  const introId = useId();
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  async function handleClick() {
    if (pending) {
      return;
    }
    setError(null);
    setPending(true);
    try {
      await onSignOutAll();
    } catch (caught) {
      setError(caught);
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-labelledby={headingId} className="pt-6 pb-4">
      <h3 id={headingId} className="font-display text-h3 font-semibold">
        {t.accountSecurity.signOutAll}
      </h3>
      <p id={introId} className="mt-1 text-ui text-ink-2">
        {t.accountSecurity.signOutAllIntro}
      </p>
      <Button
        block
        className="mt-4"
        aria-describedby={introId}
        aria-disabled={pending}
        aria-busy={pending}
        onClick={() => {
          void handleClick();
        }}
      >
        {pending ? t.accountSecurity.signingOutAll : t.accountSecurity.signOutAll}
      </Button>
      {error !== null && (
        <p role="alert" className="mt-3 text-ui font-medium text-error">
          {describeError(error, t)}
        </p>
      )}
    </section>
  );
}

/** What a standard account can do about its own security; a demo account has no password. */
export function AccountSecurityPanel({ onSignOutAll }: { onSignOutAll: () => Promise<void> }) {
  return (
    <div className="divide-y divide-rule px-4">
      <ChangePasswordForm />
      <SignOutEverywhere onSignOutAll={onSignOutAll} />
    </div>
  );
}
