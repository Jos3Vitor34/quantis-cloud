import { createContext, useContext } from "react";
import type { ReactNode } from "react";

import { cx } from "./cx";

/*
 * FRONTEND_DESIGN.md §5. Rows are 36px by default (20px line + 2 × 8px padding) and 28px
 * when compact (2 × 4px), plus the 1px rule. Numbers are right-aligned in lining tabular
 * figures, and the header of a numeric column is aligned with them.
 */

export type Density = "default" | "compact";

const DensityContext = createContext<Density>("default");

const CELL_PADDING: Record<Density, string> = {
  default: "px-3 py-2",
  compact: "px-3 py-1",
};

export interface TableRegionProps {
  /** Accessible name of the scrolling region, e.g. "Findings table". */
  label: string;
  children: ReactNode;
  className?: string;
}

/** The table's frame: a surface with a hairline. Wide tables scroll here, never the page. */
export function TableRegion({ label, children, className }: TableRegionProps) {
  return (
    <div
      // Focusable so keyboard users can scroll a table wider than the screen.
      tabIndex={0}
      role="region"
      aria-label={label}
      className={cx(
        "overflow-x-auto rounded-lg border border-rule bg-surface shadow-panel focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen",
        className,
      )}
    >
      {children}
    </div>
  );
}

export interface DataTableProps {
  /** The table's name for assistive technology; rendered visually hidden. */
  caption: string;
  density?: Density;
  children: ReactNode;
  className?: string;
}

export function DataTable({ caption, density = "default", children, className }: DataTableProps) {
  return (
    <DensityContext.Provider value={density}>
      <table className={cx("w-full text-left text-ui", className)}>
        <caption className="sr-only">{caption}</caption>
        {children}
      </table>
    </DensityContext.Provider>
  );
}

interface CellProps {
  /** A figure: right-aligned, lining tabular numerals. */
  numeric?: boolean;
  children?: ReactNode;
  className?: string;
}

function alignment(numeric: boolean): string {
  return numeric ? "text-right tabular-nums lining-nums" : "text-left";
}

/** A column header: sunken, label-sized, tertiary ink, sentence case. */
export function HeaderCell({ numeric = false, children, className }: CellProps) {
  const density = useContext(DensityContext);
  return (
    <th
      scope="col"
      className={cx(
        "border-b border-rule-strong bg-sunken text-label font-medium whitespace-nowrap text-ink-3",
        CELL_PADDING[density],
        alignment(numeric),
        className,
      )}
    >
      {children}
    </th>
  );
}

/** The first cell of a body row when it names the row (a column, a digit). */
export function RowHeaderCell({ children, className }: Omit<CellProps, "numeric">) {
  const density = useContext(DensityContext);
  return (
    <th
      scope="row"
      className={cx("align-top text-left text-ui font-medium", CELL_PADDING[density], className)}
    >
      {children}
    </th>
  );
}

export function Cell({ numeric = false, children, className }: CellProps) {
  const density = useContext(DensityContext);
  return (
    <td className={cx("align-top text-ui", CELL_PADDING[density], alignment(numeric), className)}>
      {children}
    </td>
  );
}

export interface RowProps {
  /** The row responds to a click: it gets the sunken hover. Plain rows never change on hover. */
  interactive?: boolean;
  children: ReactNode;
  className?: string;
}

/** A body row, divided from the next by a hairline; no zebra stripes. */
export function Row({ interactive = false, children, className }: RowProps) {
  return (
    <tr
      className={cx(
        "border-b border-rule last:border-b-0",
        interactive &&
          "transition-colors duration-120 ease-out hover:bg-sunken motion-reduce:transition-none",
        className,
      )}
    >
      {children}
    </tr>
  );
}
