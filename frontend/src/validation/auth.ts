import { en } from "../i18n/en";
import type { Messages } from "../i18n/messages";
import type { ErrorCode } from "../types/auth";

export type CredentialField = "email" | "password";

export type ValidationKey = keyof Messages["validation"];

/**
 * A field message kept as data and worded at render time, so it follows a language switch:
 * a dictionary key (with its number, if it takes one), or the server's text (shown as is, or
 * in the active language when the UI words its `code`).
 */
export type FieldMessage =
  | { key: ValidationKey; value?: number }
  | { server: string; code?: ErrorCode };

export type FieldErrors = Partial<Record<CredentialField, FieldMessage>>;

/** The text of a field message in the language of `messages` (English by default). */
export function fieldMessageText(message: FieldMessage, messages: Messages = en): string {
  if ("server" in message) {
    const worded = message.code !== undefined ? messages.errors.codes[message.code] : undefined;
    return worded ?? message.server;
  }
  const entry = messages.validation[message.key];
  return typeof entry === "function" ? entry(message.value ?? 0) : entry;
}

export const PASSWORD_MIN_LENGTH = 8;
export const PASSWORD_MAX_LENGTH = 128;
export const EMAIL_MAX_LENGTH = 255;

// Registration needs a dotted domain; sign-in only needs the "@" shape the server checks, so a
// demo address (`@demo.quantis.local`) still reaches the server and gets the same 401.
const REGISTER_EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const SIGN_IN_EMAIL = /^[^\s@]+@[^\s@]+$/;

/** The server normalizes with `strip().lower()`; the form only trims what it sends. */
export function normalizeEmail(email: string): string {
  return email.trim();
}

function validateEmail(email: string, shape: RegExp): FieldMessage | undefined {
  const value = normalizeEmail(email);
  if (value === "") {
    return { key: "emailRequired" };
  }
  if (value.length > EMAIL_MAX_LENGTH) {
    return { key: "emailTooLong", value: EMAIL_MAX_LENGTH };
  }
  return shape.test(value) ? undefined : { key: "emailInvalid" };
}

function collect(
  email: FieldMessage | undefined,
  password: FieldMessage | undefined,
): FieldErrors {
  const errors: FieldErrors = {};
  if (email !== undefined) {
    errors.email = email;
  }
  if (password !== undefined) {
    errors.password = password;
  }
  return errors;
}

/** Sign-in never teaches the password rules: it only needs something to send. */
export function validateSignIn(email: string, password: string): FieldErrors {
  return collect(
    validateEmail(email, SIGN_IN_EMAIL),
    password === "" ? { key: "passwordRequired" } : undefined,
  );
}

function validateNewPassword(password: string): FieldMessage | undefined {
  if (password === "") {
    return { key: "newPasswordRequired" };
  }
  if (password.length < PASSWORD_MIN_LENGTH) {
    return { key: "passwordTooShort", value: PASSWORD_MIN_LENGTH };
  }
  if (password.length > PASSWORD_MAX_LENGTH) {
    return { key: "passwordTooLong", value: PASSWORD_MAX_LENGTH };
  }
  if (!/[A-Za-z]/.test(password)) {
    return { key: "passwordLetter" };
  }
  return /\d/.test(password) ? undefined : { key: "passwordNumber" };
}

export type PasswordChangeField = "currentPassword" | "newPassword" | "confirmation";

export type PasswordChangeErrors = Partial<Record<PasswordChangeField, FieldMessage>>;

/** Mirrors the `ChangePasswordRequest` rules in specs/openapi.yaml, plus the confirmation. */
export function validatePasswordChange(
  currentPassword: string,
  newPassword: string,
  confirmation: string,
): PasswordChangeErrors {
  const errors: PasswordChangeErrors = {};
  if (currentPassword === "") {
    errors.currentPassword = { key: "currentPasswordRequired" };
  }
  const weakness = validateNewPassword(newPassword);
  if (weakness !== undefined) {
    errors.newPassword = weakness;
  } else if (newPassword === currentPassword) {
    errors.newPassword = { key: "passwordUnchanged" };
  }
  if (confirmation === "") {
    errors.confirmation = { key: "confirmationRequired" };
  } else if (confirmation !== newPassword) {
    errors.confirmation = { key: "confirmationDiffers" };
  }
  return errors;
}

/** Mirrors the `UserRegisterRequest` rules in specs/openapi.yaml; the server stays the authority. */
export function validateRegistration(email: string, password: string): FieldErrors {
  return collect(validateEmail(email, REGISTER_EMAIL), validateNewPassword(password));
}

/**
 * Maps a 422 `detail` of the form "<loc>: <msg>; <loc>: <msg>" to form fields. Fields are
 * matched by the last segment of `loc` ("body.password" -> password), never by message text.
 * Only the first message per field is kept. The text is the server's, shown as is.
 */
function errorsByField<Field extends string>(
  detail: string,
  fields: ReadonlyMap<string, Field>,
): Partial<Record<Field, FieldMessage>> {
  const errors: Partial<Record<Field, FieldMessage>> = {};
  for (const part of detail.split("; ")) {
    const separator = part.indexOf(": ");
    if (separator === -1) {
      continue;
    }
    const field = fields.get(part.slice(0, separator).split(".").at(-1) ?? "");
    const message = part.slice(separator + 2).trim();
    if (field !== undefined && message !== "") {
      errors[field] ??= { server: message };
    }
  }
  return errors;
}

const CREDENTIAL_FIELDS: ReadonlyMap<string, CredentialField> = new Map([
  ["email", "email"],
  ["password", "password"],
]);

const PASSWORD_CHANGE_FIELDS: ReadonlyMap<string, PasswordChangeField> = new Map([
  ["current_password", "currentPassword"],
  ["new_password", "newPassword"],
]);

/** The fields of the sign-in and registration forms that a 422 `detail` names. */
export function fieldErrorsFromDetail(detail: string): FieldErrors {
  return errorsByField(detail, CREDENTIAL_FIELDS);
}

/** The fields of the password change form that a 422 `detail` names. */
export function passwordChangeErrorsFromDetail(detail: string): PasswordChangeErrors {
  return errorsByField(detail, PASSWORD_CHANGE_FIELDS);
}
