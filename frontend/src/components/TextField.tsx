import { forwardRef } from "react";

interface TextFieldProps {
  id: string;
  label: string;
  type: "email" | "password" | "text";
  autoComplete: string;
  value: string;
  onChange: (value: string) => void;
  /** Always-visible guidance, read out with the field. */
  hint?: string;
  error?: string;
  maxLength?: number;
}

/** A labelled input whose error and hint are exposed as its accessible description. */
export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { id, label, type, autoComplete, value, onChange, hint, error, maxLength },
  ref,
) {
  const errorId = `${id}-error`;
  const hintId = `${id}-hint`;
  const describedBy = [error !== undefined && errorId, hint !== undefined && hintId]
    .filter((part): part is string => part !== false)
    .join(" ");

  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium">
        {label}
      </label>
      <input
        ref={ref}
        id={id}
        name={id}
        type={type}
        autoComplete={autoComplete}
        maxLength={maxLength}
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={describedBy === "" ? undefined : describedBy}
        spellCheck={false}
        autoCapitalize="none"
        className="mt-1 block w-full rounded-md border border-ink/50 bg-white px-3 py-2 text-base focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-invalid:border-2 aria-invalid:border-error"
      />
      {error !== undefined && (
        <p id={errorId} className="mt-1 text-sm font-medium text-error">
          {error}
        </p>
      )}
      {hint !== undefined && (
        <p id={hintId} className="mt-1 text-sm">
          {hint}
        </p>
      )}
    </div>
  );
});
