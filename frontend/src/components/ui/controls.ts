/*
 * Shared control classes (FRONTEND_DESIGN.md §3.3). One filled button per view (`primary`);
 * every other action is outlined (`secondary`) or a link. Inputs stay at 16px so phones do not
 * zoom on focus. `aria-disabled` (not `disabled`) keeps keyboard focus on busy buttons; `busy`
 * picks the cursor: `wait` while something runs, `not-allowed` for an unavailable action.
 */

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen";
const TRANSITION = "transition-colors duration-120 ease-out motion-reduce:transition-none";

const VARIANT = {
  primary: "bg-pen text-white hover:bg-pen-deep aria-disabled:opacity-70 aria-disabled:hover:bg-pen",
  secondary:
    "border border-rule-strong bg-surface text-ink hover:border-pen hover:text-pen aria-disabled:opacity-60 aria-disabled:hover:border-rule-strong aria-disabled:hover:text-ink",
} as const;

const SIZE = {
  sm: "px-3 py-1.5 text-ui",
  md: "px-4 py-2 text-ui",
  lg: "px-6 py-3 text-prose",
} as const;

const DISABLED_CURSOR = {
  wait: "aria-disabled:cursor-wait",
  "not-allowed": "aria-disabled:cursor-not-allowed",
} as const;

export interface ButtonStyle {
  variant: keyof typeof VARIANT;
  size?: keyof typeof SIZE;
  /** The cursor shown while `aria-disabled` is true. */
  disabledCursor?: keyof typeof DISABLED_CURSOR;
  /** Stretch to the container (rail forms). */
  block?: boolean;
}

export function buttonClass({
  variant,
  size = "md",
  disabledCursor = "wait",
  block = false,
}: ButtonStyle): string {
  return [
    block ? "flex w-full" : "inline-flex",
    "items-center justify-center rounded-md font-medium",
    VARIANT[variant],
    SIZE[size],
    DISABLED_CURSOR[disabledCursor],
    FOCUS,
    TRANSITION,
  ].join(" ");
}

/** Text actions inside sentences and headers. */
export const LINK = `font-medium text-pen underline underline-offset-4 hover:text-pen-deep ${FOCUS}`;

export const FIELD_LABEL = "block text-label font-medium text-ink-2";

/** Inputs, selects and textareas. */
export const FIELD = `mt-1 block w-full rounded-md border border-rule-strong bg-surface px-3 py-2 text-base text-ink aria-invalid:border-error ${FOCUS}`;

/** A row of a rail list: two lines, the selected one tinted with the pen. */
export const RAIL_ITEM = `block w-full px-4 py-2.5 text-left hover:bg-sunken aria-[current=true]:bg-pen-tint focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-pen ${TRANSITION}`;

/** A small group name above a rail list ("Audits", "Evaluated batches"). */
export const RAIL_HEADING = "px-4 pt-4 pb-2 text-label font-medium text-ink-3";
