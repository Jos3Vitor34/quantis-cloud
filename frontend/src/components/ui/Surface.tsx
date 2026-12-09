import type { HTMLAttributes, ReactNode } from "react";

import { cx } from "./cx";

/*
 * FRONTEND_DESIGN.md §3.3. Depth is a step in luminance plus a 1px rule:
 * ledger (page) → surface (panels, raised) and sunken (wells, inputs, identifiers).
 * Radius follows the level: 8px panels, 6px wells and controls, 2px chips.
 */

type PanelElement = "section" | "div" | "article" | "aside";

export interface PanelProps extends HTMLAttributes<HTMLElement> {
  /** Defaults to `section`; give it an accessible name when it is one. */
  as?: PanelElement;
  children: ReactNode;
}

/** A raised surface: panels, report blocks, forms. */
export function Panel({ as: Element = "section", className, children, ...rest }: PanelProps) {
  return (
    <Element
      {...rest}
      className={cx(
        "rounded-lg border border-rule bg-surface p-4 shadow-panel transition-shadow duration-200 md:p-6 motion-reduce:transition-none",
        className,
      )}
    >
      {children}
    </Element>
  );
}

export interface InsetProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
}

/** A sunken well inside a surface: payloads, raw values, empty-state trays. */
export function Inset({ className, children, ...rest }: InsetProps) {
  return (
    <div {...rest} className={cx("rounded-md border border-rule bg-sunken p-3", className)}>
      {children}
    </div>
  );
}

/**
 * Transaction ids, storage keys and neutralized formula payloads: the only text set in the
 * monospace face. Numbers, dates and labels stay in the sans.
 */
export function Identifier({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <code
      className={cx(
        "rounded-xs border border-rule bg-sunken px-1 py-px font-mono text-[0.9em] [overflow-wrap:anywhere]",
        className,
      )}
    >
      {children}
    </code>
  );
}

/** Subtle shimmer placeholder shown while panels or lists are loading. */
export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cx(
        "animate-shimmer rounded-md bg-sunken motion-reduce:animate-none",
        className,
      )}
    />
  );
}
