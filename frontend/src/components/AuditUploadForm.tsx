import { useId, useRef, useState } from "react";
import type { ChangeEvent, DragEvent, FormEvent } from "react";

import { TextField } from "./TextField";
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
      className="max-w-2xl"
    >
      <h2 id={headingId} className="font-display text-2xl font-semibold">
        Audit a spreadsheet
      </h2>
      <p className="mt-2 max-w-[60ch] leading-relaxed">
        Upload a ledger or export to check it for duplicate rows, outliers, formula injection and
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
        className="mt-6 rounded-lg border-2 border-dashed border-ink/40 bg-white/60 px-5 py-8 text-center transition-colors has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-offset-2 has-[input:focus-visible]:outline-pen data-dragging:border-solid data-dragging:border-pen data-dragging:bg-white motion-reduce:transition-none"
      >
        <p className="font-display text-lg">Drop a .csv or .xlsx file here</p>
        <p className="mt-1">
          or{" "}
          <label
            htmlFor={inputId}
            className="cursor-pointer font-medium text-pen underline underline-offset-4 hover:text-pen-deep"
          >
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
        <p id={limitId} className="mt-4 text-sm">
          <span className={isDemo ? "rounded-sm bg-flag px-1.5 py-0.5 font-medium" : undefined}>
            {limitText}
          </span>
        </p>
        {file !== null && (
          <p className="mt-4 font-medium break-all">
            Selected: {file.name} ({formatSize(file.size)})
          </p>
        )}
      </div>

      <div className="mt-6">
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
        className="mt-6 rounded-md bg-pen px-6 py-3 text-base font-medium text-white hover:bg-pen-deep focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70"
      >
        {pending ? "Uploading…" : "Start audit"}
      </button>

      {error !== null && (
        <p role="alert" className="mt-4 max-w-[60ch] font-medium text-error">
          {error}
        </p>
      )}
      {uploaded !== null && (
        <p role="status" className="mt-4 max-w-[60ch] font-medium">
          {uploaded.filename} was uploaded. The audit is {STATUS_WORDS[uploaded.status]}.
        </p>
      )}
    </form>
  );
}
