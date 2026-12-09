import { useId, useRef, useState } from "react";
import type { ChangeEvent, DragEvent, FormEvent } from "react";

import { TextField } from "./TextField";
import { ProvenanceTag } from "./ui/Badges";
import { Button } from "./ui/Button";
import { LINK } from "./ui/controls";
import { useAuth } from "../context/AuthContext";
import { useI18n } from "../i18n/I18nProvider";
import type { Locale, Messages } from "../i18n/messages";
import { uploadAuditSpreadsheet } from "../services/auditApi";
import { describeError } from "../services/describeError";
import type { AuditJobResponse } from "../types/audit";

// Mirrors MAX_UPLOAD_BYTES_DEMO / MAX_UPLOAD_BYTES_STANDARD so an oversized file is refused
// before it is sent. The server enforces the real limits either way.
const DEMO_LIMIT_BYTES = 5_242_880;
const STANDARD_LIMIT_BYTES = 26_214_400;
const BYTES_PER_MB = 1024 * 1024;
const ACCEPTED_EXTENSIONS = [".csv", ".xlsx"];
const KEY_COLUMNS_MAX_LENGTH = 1000;

function formatSize(bytes: number, locale: Locale): string {
  if (bytes < 1024) {
    return `${String(bytes)} B`;
  }
  if (bytes < BYTES_PER_MB) {
    return `${String(Math.round(bytes / 1024))} KB`;
  }
  const megabytes = new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(bytes / BYTES_PER_MB);
  return `${megabytes} MB`;
}

/** Kept as data and worded at render time, so it follows a language switch. */
type UploadProblem =
  | { kind: "no-file" }
  | { kind: "wrong-type"; name: string }
  | { kind: "too-large"; name: string; megabytes: number }
  | { kind: "api"; error: unknown };

function problemWith(file: File, limitBytes: number): UploadProblem | null {
  const name = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return { kind: "wrong-type", name: file.name };
  }
  if (file.size > limitBytes) {
    return { kind: "too-large", name: file.name, megabytes: limitBytes / BYTES_PER_MB };
  }
  return null;
}

function problemText(problem: UploadProblem, t: Messages): string {
  switch (problem.kind) {
    case "no-file":
      return t.upload.chooseFirst;
    case "wrong-type":
      return t.upload.wrongType(problem.name);
    case "too-large":
      return t.upload.tooLarge(problem.name, problem.megabytes);
    case "api":
      return describeError(problem.error, t);
  }
}

interface AuditUploadFormProps {
  /** Demo sessions get the 5 MB tier; standard accounts get 25 MB. */
  isDemo: boolean;
  onUploaded?: (job: AuditJobResponse) => void;
}

/** Upload panel for `POST /api/v1/audits`: drop or pick a spreadsheet, optionally name keys. */
export function AuditUploadForm({ isDemo, onUploaded }: AuditUploadFormProps) {
  const { authorizedRequest } = useAuth();
  const { t, locale } = useI18n();
  const headingId = useId();
  const inputId = useId();
  const limitId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [keyColumns, setKeyColumns] = useState("");
  const [dragging, setDragging] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<UploadProblem | null>(null);
  const [uploaded, setUploaded] = useState<AuditJobResponse | null>(null);

  const limitBytes = isDemo ? DEMO_LIMIT_BYTES : STANDARD_LIMIT_BYTES;
  const limitText = isDemo ? t.upload.demoLimit : t.upload.standardLimit;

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
      setError({ kind: "no-file" });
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
      setError({ kind: "api", error: caught });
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
        {t.upload.heading}
      </h3>
      <p className="mt-1 text-ui text-ink-2">{t.upload.intro}</p>

      <div
        role="group"
        aria-label={t.upload.fileGroup}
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
        <p className="font-display text-prose">{t.upload.drop}</p>
        <p className="mt-1 text-ui text-ink-2">
          {t.upload.or}{" "}
          <label htmlFor={inputId} className={`cursor-pointer ${LINK}`}>
            {t.upload.choose}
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
            {t.upload.selected(file.name, formatSize(file.size, locale))}
          </p>
        )}
      </div>

      <div className="mt-4">
        <TextField
          id={`${inputId}-keys`}
          label={t.upload.keyColumns}
          type="text"
          autoComplete="off"
          value={keyColumns}
          onChange={setKeyColumns}
          maxLength={KEY_COLUMNS_MAX_LENGTH}
          hint={t.upload.keyColumnsHint}
        />
      </div>

      <Button
        type="submit"
        variant="primary"
        block
        // aria-disabled instead of `disabled` keeps keyboard focus on the button.
        aria-disabled={pending}
        aria-busy={pending}
        className="mt-4"
      >
        {pending ? t.upload.uploading : t.upload.start}
      </Button>

      {error !== null && (
        <p role="alert" className="mt-3 text-ui font-medium text-error">
          {problemText(error, t)}
        </p>
      )}
      {uploaded !== null && (
        <p role="status" className="mt-3 text-ui font-medium">
          {t.upload.done(uploaded.filename, t.upload.statusWord[uploaded.status])}
        </p>
      )}
    </form>
  );
}
