import { useId, useRef, useState } from "react";
import type { FormEvent } from "react";

import { TextField } from "./TextField";
import { Button } from "./ui/Button";
import { LINK } from "./ui/controls";
import { cx } from "./ui/cx";
import { PAGE_WIDTH } from "./ui/layout";
import { useAuth } from "../context/AuthContext";
import type { Attempt, AttemptOutcome } from "../hooks/useAttempt";
import { useI18n } from "../i18n/I18nProvider";
import type { Messages } from "../i18n/messages";
import { ApiError } from "../services/authApi";
import { describeError } from "../services/describeError";
import type { ChangePasswordRequest } from "../types/auth";
import {
  fieldMessageText,
  passwordChangeErrorsFromDetail,
  validatePasswordChange,
} from "../validation/auth";
import type { PasswordChangeErrors } from "../validation/auth";

/** Held by the page, so both outlive the panel. */
export interface AccountSecurityActions {
  passwordChange: Attempt<[ChangePasswordRequest]>;
  signOutAll: Attempt<[]>;
}

/** What a refused change says about each field; empty when it is about none of them. */
function refusedFields(outcome: AttemptOutcome | null): PasswordChangeErrors {
  if (outcome === null || outcome.done || !(outcome.error instanceof ApiError)) {
    return {};
  }
  if (outcome.error.errorCode === "AUTH_INVALID_CREDENTIALS") {
    return { currentPassword: { key: "currentPasswordIncorrect" } };
  }
  return outcome.error.status === 422
    ? passwordChangeErrorsFromDetail(outcome.error.message)
    : {};
}

function failureText(error: unknown, t: Messages): string {
  if (error instanceof ApiError && error.kind === "password_change_unconfirmed") {
    return describeError(error, t);
  }
  const fields = refusedFields({ done: false, error });
  const field = fields.currentPassword ?? fields.newPassword;
  const reason = field === undefined ? describeError(error, t) : fieldMessageText(field, t);
  return `${t.accountSecurity.notChanged} ${reason}`;
}

function Notice({
  tone,
  text,
  onDismiss,
}: {
  tone: "done" | "failed";
  text: string;
  onDismiss: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      className={cx(
        "flex items-start justify-between gap-4 rounded-md border px-3 py-2 text-ui font-medium",
        tone === "done"
          ? "border-clear/30 bg-clear-tint text-clear"
          : "border-error/30 bg-alarm text-error",
      )}
    >
      <p role={tone === "done" ? "status" : "alert"} className="min-w-0">
        {text}
      </p>
      <button type="button" onClick={onDismiss} className={cx(LINK, "shrink-0")}>
        {t.accountSecurity.dismiss}
      </button>
    </div>
  );
}

/** How the panel's actions ended, for the page to show while the panel is closed. */
export function AccountSecurityNotices({ passwordChange, signOutAll }: AccountSecurityActions) {
  const { t } = useI18n();
  const changed = passwordChange.outcome;
  // Signing out everywhere leaves the page when it works, so only a failure is ever shown.
  const failure = signOutAll.outcome?.done === false ? signOutAll.outcome : null;
  if (changed === null && failure === null) {
    return null;
  }
  return (
    <div className={`${PAGE_WIDTH} space-y-2 pb-2`}>
      {changed !== null && (
        <Notice
          tone={changed.done ? "done" : "failed"}
          text={changed.done ? t.accountSecurity.changed : failureText(changed.error, t)}
          onDismiss={passwordChange.dismiss}
        />
      )}
      {failure !== null && (
        <Notice
          tone="failed"
          text={`${t.accountSecurity.signOutAllFailed} ${describeError(failure.error, t)}`}
          onDismiss={signOutAll.dismiss}
        />
      )}
    </div>
  );
}

function ChangePasswordForm({ change }: { change: AccountSecurityActions["passwordChange"] }) {
  const { pending, outcome } = change;
  const { session } = useAuth();
  const { t } = useI18n();
  const headingId = useId();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [invalidFields, setInvalidFields] = useState<PasswordChangeErrors>({});
  const currentRef = useRef<HTMLInputElement>(null);
  const newRef = useRef<HTMLInputElement>(null);
  const confirmationRef = useRef<HTMLInputElement>(null);

  // Submitting drops the last outcome before it checks the fields, so only one of these has any.
  const refused = refusedFields(outcome);
  const fieldErrors = { ...refused, ...invalidFields };

  /** Focuses the first field that has an error; false when there is none. */
  function focusFirstError(errors: PasswordChangeErrors): boolean {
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
    change.dismiss();
    const invalid = validatePasswordChange(currentPassword, newPassword, confirmation);
    setInvalidFields(invalid);
    if (focusFirstError(invalid)) {
      return;
    }

    // The panel may be closed by the time this resolves; the page then shows the outcome.
    const result = await change.submit({
      current_password: currentPassword,
      new_password: newPassword,
    });
    if (result.done) {
      setCurrentPassword("");
      setNewPassword("");
      setConfirmation("");
      return;
    }
    const errors = refusedFields(result);
    if (errors.currentPassword !== undefined) {
      // The new password stays; a refused one is retyped, not edited.
      setCurrentPassword("");
    }
    focusFirstError(errors);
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
        {outcome?.done === true && (
          <p
            role="status"
            className="rounded-md border border-clear/30 bg-clear-tint px-3 py-2 text-ui font-medium text-clear"
          >
            {t.accountSecurity.changed}
          </p>
        )}
        {outcome?.done === false && Object.keys(refused).length === 0 && (
          <p role="alert" className="text-ui font-medium text-error">
            {describeError(outcome.error, t)}
          </p>
        )}
      </div>
    </form>
  );
}

function SignOutEverywhere({ attempt }: { attempt: Attempt<[]> }) {
  const { pending, outcome } = attempt;
  const { t } = useI18n();
  const headingId = useId();
  const introId = useId();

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
          if (!pending) {
            void attempt.submit();
          }
        }}
      >
        {pending ? t.accountSecurity.signingOutAll : t.accountSecurity.signOutAll}
      </Button>
      {outcome?.done === false && (
        <p role="alert" className="mt-3 text-ui font-medium text-error">
          {describeError(outcome.error, t)}
        </p>
      )}
    </section>
  );
}

/** What a standard account can do about its own security; a demo account has no password. */
export function AccountSecurityPanel({ passwordChange, signOutAll }: AccountSecurityActions) {
  return (
    <div className="divide-y divide-rule px-4">
      <ChangePasswordForm change={passwordChange} />
      <SignOutEverywhere attempt={signOutAll} />
    </div>
  );
}
