import { useId, useRef, useState } from "react";
import type { ChangeEvent, DragEvent, FormEvent } from "react";

import { TextField } from "./TextField";
import { ProvenanceTag } from "./ui/Badges";
import { buttonClass, LINK } from "./ui/controls";
import { useAuth } from "../context/AuthContext";
import { uploadAuditSpreadsheet } from "../services/auditApi";
import { describeError } from "../services/describeError";
import type { AuditJobResponse, AuditJobStatus } from "../types/audit";

// Mirrors MAX_UPLOAD_BYTES_DEMO / MAX_UPLOAD_BYTES_STANDARD so an oversized file is refused
// before it is sent. The server enforces the real limits either way.
const DEMO_LIMIT_BYTES = 5_242_880;
const STANDARD_LIMIT_BYTES = 26_214_400;
const BYTES_PER_MB = 1024 * 1024;
const ACCEPTED_EXTENSIONS = [".csv", ".xlsx"];
const KEY_COLUMNS_MAX_LENGTH = 1000;

const STATUS_WORDS: Record<AuditJobStatus, string> = {
  PENDING: "pending",
  PROCESSING: "running",
  COMPLETED: "complete",
  FAILED: "failed",
};

function formatSize(bytes: number): string {
  if (bytes < 1024) {
    return `${String(bytes)} B`;
  }
  if (bytes < BYTES_PER_MB) {
    return `${String(Math.round(bytes / 1024))} KB`;
  }
  return `${(bytes / BYTES_PER_MB).toFixed(1)} MB`;
}

function problemWith(file: File, limitBytes: number): string | null {
  const name = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return `${file.name} is not a .csv or .xlsx file.`;
  }
  if (file.size > limitBytes) {
    return `${file.name} is larger than the ${String(limitBytes / BYTES_PER_MB)} MB upload limit.`;
  }
  return null;
}

interface AuditUploadFormProps {
  /** Demo sessions get the 5 MB tier; standard accounts get 25 MB. */
  isDemo: boolean;
  onUploaded?: (job: AuditJobResponse) => void;
}

/** Upload panel for `POST /api/v1/audits`: drop or pick a spreadsheet, optionally name keys. */
export function AuditUploadForm({ isDemo, onUploaded }: AuditUploadFormProps) {
  const { authorizedRequest } = useAuth();
  const headingId = useId();
  const inputId = useId();
  const limitId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [keyColumns, setKeyColumns] = useState("");
  const [dragging, setDragging] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploaded, setUploaded] = useState<AuditJobResponse | null>(null);

  const limitBytes = isDemo ? DEMO_LIMIT_BYTES : STANDARD_LIMIT_BYTES;
  const limitText = isDemo ? "Up to 5 MB in Demo mode" : "Up to 25 MB";

  function choose(next: File | null) {
    setFile(next);
    setError(null);
    setUploaded(null);
  }

  function handleInputChange(event: ChangeEvent<HTMLInputElement>) {
    choose(event.target.files?.[0] ?? null);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    // Without preventDefault the browser opens the dropped file instead of handing it over.
    event.preventDefault();
    setDragging(true);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped !== undefined) {
      choose(dropped);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) {
      return;
    }
    if (file === null) {
      setError("Choose a .csv or .xlsx file to audit.");
      return;
    }
    const problem = problemWith(file, limitBytes);
    if (problem !== null) {
      setError(problem);
      return;
    }
    setPending(true);
    setError(null);
    setUploaded(null);
    try {
      const job = await authorizedRequest((accessToken) =>
        uploadAuditSpreadsheet(accessToken, file, keyColumns),
      );
      setUploaded(job);
      setFile(null);
      setKeyColumns("");
      if (inputRef.current !== null) {
        inputRef.current.value = "";
      }
      onUploaded?.(job);
    } catch (caught) {
      setError(describeError(caught));
    } finally {
      setPending(false);
    }
  }

  return (
    <form
      aria-labelledby={headingId}
      noValidate
      onSubmit={(event) => {
        void handleSubmit(event);
      }}
      className="p-4"
    >
      <h3 id={headingId} className="font-display text-h3 font-semibold">
        Audit a spreadsheet
      </h3>
      <p className="mt-1 text-ui text-ink-2">
        Check a ledger or export for duplicate rows, outliers, formula injection and
        Benford&rsquo;s Law deviations.
      </p>

      <div
        role="group"
        aria-label="Spreadsheet file"
        onDragOver={handleDragOver}
        onDragLeave={(event) => {
          // Moving between the tray's own children also fires dragleave; ignore those.
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
            setDragging(false);
          }
        }}
        onDrop={handleDrop}
        data-dragging={dragging || undefined}
        className="mt-4 rounded-md border border-dashed border-rule-strong bg-sunken px-4 py-6 text-center transition-colors duration-120 has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-offset-2 has-[input:focus-visible]:outline-pen data-dragging:border-solid data-dragging:border-pen data-dragging:bg-pen-tint motion-reduce:transition-none"
      >
        <p className="font-display text-prose">Drop a .csv or .xlsx file here</p>
        <p className="mt-1 text-ui text-ink-2">
          or{" "}
          <label htmlFor={inputId} className={`cursor-pointer ${LINK}`}>
            choose a file
          </label>
        </p>
        <input
          ref={inputRef}
          id={inputId}
          name="file"
          type="file"
          accept=".csv,.xlsx"
          aria-describedby={limitId}
          onChange={handleInputChange}
          className="sr-only"
        />
        <p id={limitId} className="mt-3 text-ui text-ink-3">
          {isDemo ? <ProvenanceTag tone="highlight">{limitText}</ProvenanceTag> : limitText}
        </p>
        {file !== null && (
          <p className="mt-3 text-ui font-medium break-all">
            Selected: {file.name} ({formatSize(file.size)})
          </p>
        )}
      </div>

      <div className="mt-4">
        <TextField
          id={`${inputId}-keys`}
          label="Key columns (optional)"
          type="text"
          autoComplete="off"
          value={keyColumns}
          onChange={setKeyColumns}
          maxLength={KEY_COLUMNS_MAX_LENGTH}
          hint="Comma-separated column names that identify a record, such as invoice_id, vendor_code. Used to find partial duplicates; leave blank to let Quantis pick them."
        />
      </div>

      <button
        type="submit"
        // aria-disabled instead of `disabled` keeps keyboard focus on the button.
        aria-disabled={pending}
        aria-busy={pending}
        className={`mt-4 ${buttonClass({ variant: "primary", block: true })}`}
      >
        {pending ? "Uploading…" : "Start audit"}
      </button>

      {error !== null && (
        <p role="alert" className="mt-3 text-ui font-medium text-error">
          {error}
        </p>
      )}
      {uploaded !== null && (
        <p role="status" className="mt-3 text-ui font-medium">
          {uploaded.filename} was uploaded. The audit is {STATUS_WORDS[uploaded.status]}.
        </p>
      )}
    </form>
  );
}
