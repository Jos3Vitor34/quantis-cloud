import { useId } from "react";
import type { ReactNode } from "react";

export interface MasterDetailProps {
  title: string;
  description?: ReactNode;
  /** The list and its form: a 280px surface beside the detail from `lg`, above it before. */
  rail: ReactNode;
  /** The selected item. */
  children: ReactNode;
}

/**
 * One workspace (FRONTEND_DESIGN.md §6): a titled region whose rail holds the list of items and
 * the form that adds one, and whose detail pane shows the selected item. Below `lg` the rail
 * stacks above the detail; the page never scrolls sideways.
 */
export function MasterDetail({ title, description, rail, children }: MasterDetailProps) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="min-w-0">
      <div className="border-b border-rule pb-3">
        <h2 id={headingId} className="font-display text-h2 font-semibold">
          {title}
        </h2>
        {description !== undefined && (
          <p className="mt-1 max-w-[65ch] text-ui text-ink-2">{description}</p>
        )}
      </div>
      <div className="mt-6 grid items-start gap-6 lg:grid-cols-[280px_minmax(0,1fr)] lg:gap-8">
        <div className="min-w-0 divide-y divide-rule rounded-lg border border-rule bg-surface">
          {rail}
        </div>
        <div className="min-w-0">{children}</div>
      </div>
    </section>
  );
}
