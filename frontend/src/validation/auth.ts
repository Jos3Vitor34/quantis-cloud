export type CredentialField = "email" | "password";
export type FieldErrors = Partial<Record<CredentialField, string>>;

export const PASSWORD_MIN_LENGTH = 8;
export const PASSWORD_MAX_LENGTH = 128;
export const EMAIL_MAX_LENGTH = 255;
export const PASSWORD_RULES_HINT = "At least 8 characters, with a letter and a number.";

// Registration needs a dotted domain; sign-in only needs the "@" shape the server checks, so a
// demo address (`@demo.quantis.local`) still reaches the server and gets the same 401.
const REGISTER_EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const SIGN_IN_EMAIL = /^[^\s@]+@[^\s@]+$/;

/** The server normalizes with `strip().lower()`; the form only trims what it sends. */
export function normalizeEmail(email: string): string {
  return email.trim();
}

function validateEmail(email: string, shape: RegExp): string | undefined {
  const value = normalizeEmail(email);
  if (value === "") {
    return "Enter your email address.";
  }
  if (value.length > EMAIL_MAX_LENGTH) {
    return `Use at most ${String(EMAIL_MAX_LENGTH)} characters.`;
  }
  return shape.test(value) ? undefined : "Enter a valid email address.";
}

function collect(email: string | undefined, password: string | undefined): FieldErrors {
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
    password === "" ? "Enter your password." : undefined,
  );
}

function validateNewPassword(password: string): string | undefined {
  if (password === "") {
    return "Enter a password.";
  }
  if (password.length < PASSWORD_MIN_LENGTH) {
    return `Use at least ${String(PASSWORD_MIN_LENGTH)} characters.`;
  }
  if (password.length > PASSWORD_MAX_LENGTH) {
    return `Use at most ${String(PASSWORD_MAX_LENGTH)} characters.`;
  }
  if (!/[A-Za-z]/.test(password)) {
    return "Include a letter.";
  }
  return /\d/.test(password) ? undefined : "Include a number.";
}

/** Mirrors the `UserRegisterRequest` rules in specs/openapi.yaml; the server stays the authority. */
export function validateRegistration(email: string, password: string): FieldErrors {
  return collect(validateEmail(email, REGISTER_EMAIL), validateNewPassword(password));
}

/**
 * Maps a 422 `detail` of the form "<loc>: <msg>; <loc>: <msg>" to form fields. Fields are
 * matched by the last segment of `loc` ("body.password" -> password), never by message text.
 * Only the first message per field is kept.
 */
export function fieldErrorsFromDetail(detail: string): FieldErrors {
  const errors: FieldErrors = {};
  for (const part of detail.split("; ")) {
    const separator = part.indexOf(": ");
    if (separator === -1) {
      continue;
    }
    const field = part.slice(0, separator).split(".").at(-1);
    const message = part.slice(separator + 2).trim();
    if ((field === "email" || field === "password") && message !== "") {
      errors[field] ??= message;
    }
  }
  return errors;
}
