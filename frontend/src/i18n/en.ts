import type { ErrorCode } from "../types/auth";

/**
 * The English dictionary: the source of the `Messages` type. Values are the interface's own
 * text, verbatim; anything that carries a value or a plural is a function.
 */
export const en = {
  language: {
    groupLabel: "Language",
    english: "English",
    portuguese: "Português (Brasil)",
    englishShort: "EN",
    portugueseShort: "PT",
  },
  login: {
    headline: "Find the entry that doesn’t add up.",
    intro:
      "Quantis Cloud checks spreadsheets for duplicates, outliers and other anomalies. Open a prefilled workspace with one click. No account needed, and the session ends after 1 hour.",
    startDemo: "Start the 1-click recruiter demo",
    startingDemo: "Starting demo…",
    signInHeading: "Sign in to your account",
    accountCreated: "Account created. Sign in to continue.",
    email: "Email",
    password: "Password",
    signIn: "Sign in",
    signingIn: "Signing in…",
    newHere: "New here?",
    createAccount: "Create an account",
    previewLabel:
      "Sample ledger in which entry 4413 is flagged as a possible duplicate of entry 4411",
    previewCaption: "Sample ledger",
    previewEntry: "Entry",
    previewVendor: "Vendor",
    previewAmount: "Amount",
    previewSeverity: "High",
    previewFinding: "Possible duplicate of entry 4411",
  },
  register: {
    heading: "Create your account",
    introBefore: "Keep your audits across sessions. Prefer to look around first? The",
    demoLink: "1-click demo",
    introAfter: "needs no account.",
    create: "Create account",
    creating: "Creating account…",
    unknownField: "Check the details you entered and try again.",
    haveAccount: "Already have an account?",
    signIn: "Sign in",
  },
  validation: {
    emailRequired: "Enter your email address.",
    emailTooLong: (max: number): string => `Use at most ${String(max)} characters.`,
    emailInvalid: "Enter a valid email address.",
    passwordRequired: "Enter your password.",
    newPasswordRequired: "Enter a password.",
    passwordTooShort: (min: number): string => `Use at least ${String(min)} characters.`,
    passwordTooLong: (max: number): string => `Use at most ${String(max)} characters.`,
    passwordLetter: "Include a letter.",
    passwordNumber: "Include a number.",
    passwordRules: "At least 8 characters, with a letter and a number.",
  },
  banner: {
    mode: "Evaluation mode.",
    endsAfter: "This demo session ends 1 hour after it started.",
    ended: "This demo session has ended. Start a new one from the login page.",
    remaining: (minutes: number): string =>
      `${String(minutes)} ${minutes === 1 ? "minute" : "minutes"} remaining.`,
    endDemo: "End demo session",
    endingDemo: "Ending demo session…",
    signOut: "Sign out",
    signingOut: "Signing out…",
  },
  errors: {
    /** Failures the frontend detects itself (`ApiError.kind`). */
    kinds: {
      network: "Unable to reach the server. Check your connection and try again.",
      timeout: "The server is taking too long to respond. Try again in a moment.",
      unexpected: "Something went wrong. Please try again.",
      malformed_export: "The export could not be started. Please try again.",
      session_ended: "Your session has ended. Sign in again.",
    },
    /** Codes the UI words itself; English shows the server's `detail` for the others. */
    codes: {
      AUDIT_JOB_NOT_COMPLETED:
        "The executive report and Excel export are available once the audit has completed.",
      AUDIT_REPORT_RATE_LIMITED: "You have generated too many executive reports. Try again later.",
      BATCH_EVALUATION_NOT_FOUND: "This batch evaluation could not be found.",
      BATCH_EVALUATION_RATE_LIMITED:
        "You have submitted too many transaction batches. Try again later.",
    } as Partial<Record<ErrorCode, string>>,
    /** A 422's text, given the server's `detail`. */
    validation: (detail: string): string => detail,
    /** A code without its own text, given the server's `detail`. */
    serverText: (detail: string): string => detail,
    /** The rate-limit messages end with this; a concrete wait replaces it. */
    laterSuffix: /\s*Try again later\.?\s*$/i,
    retryInSeconds: (seconds: number): string =>
      `Try again in ${String(seconds)} ${seconds === 1 ? "second" : "seconds"}.`,
    retryInMinutes: (minutes: number): string =>
      `Try again in about ${String(minutes)} ${minutes === 1 ? "minute" : "minutes"}.`,
  },
};
