import { forwardRef } from "react";
import type { ButtonHTMLAttributes } from "react";

import { buttonClass } from "./controls";
import type { ButtonStyle } from "./controls";
import { cx } from "./cx";

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    Partial<ButtonStyle> {}

/**
 * Shared button primitive (FRONTEND_DESIGN.md §3.3).
 * Defaults to `type="button"` and `variant="secondary"` so only the single primary action
 * per view is filled.
 */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = "secondary",
    size = "md",
    disabledCursor = "wait",
    block = false,
    type = "button",
    className,
    ...rest
  },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cx(buttonClass({ variant, size, disabledCursor, block }), className)}
      {...rest}
    />
  );
});
Button.displayName = "Button";
