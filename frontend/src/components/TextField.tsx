import { forwardRef } from "react";

import { FIELD_LABEL } from "./ui/controls";
import { Input } from "./ui/Input";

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
      <label htmlFor={id} className={FIELD_LABEL}>
        {label}
      </label>
      <Input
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
      />
      {error !== undefined && (
        <p id={errorId} className="mt-1 text-ui font-medium text-error">
          {error}
        </p>
      )}
      {hint !== undefined && (
        <p id={hintId} className="mt-1 text-ui text-ink-2">
          {hint}
        </p>
      )}
    </div>
  );
});
