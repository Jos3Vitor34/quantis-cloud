import type { HTMLAttributes } from "react";

import { cx } from "./cx";

/** Whole part, minor units (".00") and any suffix (" NOTCODE") of a formatted figure. */
export function splitMinorUnits(value: string): [string, string, string] {
  const match = /^(.*\d)([.,]\d{2})(\D*)$/.exec(value);
  if (match === null) {
    return [value, "", ""];
  }
  const [, whole = value, minor = "", suffix = ""] = match;
  return [whole, minor, suffix];
}

export interface KeyFigureProps extends HTMLAttributes<HTMLSpanElement> {
  /** The figure as it should read, already formatted: "$143,000.00", "92.55". */
  value: string;
  /** `figure` (36px) for the one total of a view; `h2` (21px) beside it. */
  size?: "figure" | "h2";
  /** The ledger's carried-total double rule. On by default. */
  ruled?: boolean;
}

/**
 * The carried total (FRONTEND_DESIGN.md §2): a serif figure in lining tabular numerals over a
 * double rule, with the minor units set smaller on the same baseline.
 */
export function KeyFigure({
  value,
  size = "figure",
  ruled = true,
  className,
  ...rest
}: KeyFigureProps) {
  const [whole, minor, suffix] = splitMinorUnits(value);
  return (
    <span
      {...rest}
      className={cx(
        "inline-block font-display tabular-nums lining-nums [overflow-wrap:anywhere]",
        size === "figure" ? "text-figure" : "text-h2",
        ruled && "border-b-4 border-double border-ink pb-0.5",
        className,
      )}
    >
      {whole}
      {minor !== "" && <span className="text-[0.6em] text-ink-2">{minor}</span>}
      {suffix}
    </span>
  );
}
