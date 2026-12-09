import { forwardRef } from "react";
import type { InputHTMLAttributes } from "react";

import { FIELD } from "./controls";
import { cx } from "./cx";

export type InputProps = InputHTMLAttributes<HTMLInputElement>;

/**
 * Shared text input primitive (FRONTEND_DESIGN.md §3.1, §3.3).
 * Sits in a `sunken` well with a `rule-strong` 1px border, 16px text to prevent mobile zoom,
 * and a visible `pen` focus outline.
 */
export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { className, ...rest },
  ref,
) {
  return <input ref={ref} className={cx(FIELD, className)} {...rest} />;
});
Input.displayName = "Input";
