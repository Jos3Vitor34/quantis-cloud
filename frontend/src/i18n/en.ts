import type {
  AnomalySeverity,
  AnomalyType,
  AuditJobStatus,
  ColumnInferredType,
} from "../types/audit";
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
  labels: {
    severity: {
      CRITICAL: "Critical",
      HIGH: "High",
      MEDIUM: "Medium",
      LOW: "Low",
    } as Record<AnomalySeverity, string>,
    status: {
      PENDING: "Pending",
      PROCESSING: "Running",
      COMPLETED: "Complete",
      FAILED: "Failed",
    } as Record<AuditJobStatus, string>,
    anomalyType: {
      BENFORD_VIOLATION: "Benford deviation",
      OUTLIER_IQR: "Outlier (IQR)",
      OUTLIER_MODIFIED_ZSCORE: "Outlier (modified z-score)",
      DUPLICATE_EXACT: "Exact duplicate",
      DUPLICATE_PARTIAL: "Partial duplicate",
      FORMULA_INJECTION: "Formula injection",
      MISSING_VALUE: "Missing value",
    } as Record<AnomalyType, string>,
    /** Shown with CSS `capitalize`. */
    columnType: {
      NUMERIC: "numeric",
      CATEGORICAL: "categorical",
      DATETIME: "datetime",
      BOOLEAN: "boolean",
      EMPTY: "empty",
    } as Record<ColumnInferredType, string>,
    sample: "Sample",
    sampleTitle: "A read-only sample included with demo sessions",
    findings: (count: number, shown: string): string =>
      `${shown} ${count === 1 ? "finding" : "findings"}`,
  },
  workspace: {
    demoHeading: "Sample audit workspace",
    heading: "Your workspace",
    signedInAs: "Signed in as",
    demoIntro: " Two sample audits are ready to explore, and you can upload your own spreadsheet.",
    auditsTitle: "Spreadsheet audits",
    auditsDescription:
      "Upload a ledger or export, then read its findings, Benford test and executive summary.",
    auditsNav: "Audits",
    loadingAudits: "Loading your audits…",
    noAudits: "No audits yet. Upload a spreadsheet to start one.",
    selectPrompt: "The report of the audit you select appears here.",
    listFailed: "Your audits could not be loaded.",
    statusFailed: "The audit status could not be refreshed.",
    reportFailed: "The report could not be loaded.",
    uploaded: (date: string): string => `Uploaded ${date}`,
    statusRegion: "Audit status",
    pending: "The audit is pending.",
    running: "The audit is running.",
    pollStopped: "It is taking longer than expected, so this page stopped checking.",
    polling: "This page checks for results every few seconds.",
    complete: (findings: string): string => `The audit is complete. ${findings}.`,
    failed: "The audit failed.",
    noReason: "No reason was recorded.",
    checkAgain: "Check again",
    loadingReport: "Loading the report…",
    rows: "Rows",
    columns: "Columns",
    findings: "Findings",
    format: "Format",
    bySeverity: "Findings by severity",
    auditedSheet: (sheet: string): string => `Audited sheet: ${sheet}. `,
    keyColumns: (columns: string): string => `Duplicates matched on ${columns}.`,
    noKeyColumns: "No key columns were found, so only exact duplicates were checked.",
    keeps: (kept: string, total: string): string =>
      ` The report keeps the ${kept} most severe of ${total} findings.`,
    benfordHeading: "Benford\u2019s Law",
    benfordIntro:
      "In natural financial data about 30% of amounts start with a 1 and under 5% with a 9. A large gap from that pattern can point to invented or manipulated figures.",
    benfordNone: "No numeric column had enough values to test.",
    benfordUntested: (columns: string): string =>
      `Not tested (too few positive values, or an ID, date or sequence column): ${columns}.`,
    columnsHeading: "Columns",
    findingsHeading: "Findings",
    columnTableLabel: "Column profile table",
    columnTableCaption: "Column profile",
    colColumn: "Column",
    colType: "Type",
    colMissing: "Missing",
    colDistinct: "Distinct",
    colMedian: "Median",
    colMin: "Min",
    colMax: "Max",
    exportButton: "Download Highlighted Excel (.xlsx)",
    exportPending: "Preparing the workbook…",
    exportHint:
      "A workpaper for offline review: KPI dashboard, the data grid with flagged cells highlighted and annotated, and the findings log.",
  },
  upload: {
    heading: "Audit a spreadsheet",
    intro:
      "Check a ledger or export for duplicate rows, outliers, formula injection and Benford\u2019s Law deviations.",
    fileGroup: "Spreadsheet file",
    drop: "Drop a .csv or .xlsx file here",
    or: "or",
    choose: "choose a file",
    demoLimit: "Up to 5 MB in Demo mode",
    standardLimit: "Up to 25 MB",
    selected: (name: string, size: string): string => `Selected: ${name} (${size})`,
    keyColumns: "Key columns (optional)",
    keyColumnsHint:
      "Comma-separated column names that identify a record, such as invoice_id, vendor_code. Used to find partial duplicates; leave blank to let Quantis pick them.",
    uploading: "Uploading…",
    start: "Start audit",
    chooseFirst: "Choose a .csv or .xlsx file to audit.",
    wrongType: (name: string): string => `${name} is not a .csv or .xlsx file.`,
    tooLarge: (name: string, megabytes: number): string =>
      `${name} is larger than the ${String(megabytes)} MB upload limit.`,
    statusWord: {
      PENDING: "pending",
      PROCESSING: "running",
      COMPLETED: "complete",
      FAILED: "failed",
    } as Record<AuditJobStatus, string>,
    done: (name: string, status: string): string =>
      `${name} was uploaded. The audit is ${status}.`,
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
