import { useId } from "react";
import type { ReactNode } from "react";

import { Button } from "./Button";
import { useDialogFocus } from "../../hooks/useDialogFocus";

export interface SlideOverProps {
  open: boolean;
  title: string;
  closeLabel: string;
  onClose: () => void;
  children: ReactNode;
}

/**
 * Accessible slide-over drawer for secondary workflows (+ New audit, + New batch, account
 * security), keeping the workspace rail focused on switching between processed items.
 */
export function SlideOver({ open, title, closeLabel, onClose, children }: SlideOverProps) {
  const titleId = useId();
  const dialogRef = useDialogFocus(open, onClose);

  if (!open) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div
        aria-hidden="true"
        onClick={onClose}
        className="fixed inset-0 bg-ink/35 backdrop-blur-[2px] transition-opacity duration-200 motion-reduce:transition-none"
      />
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-rule bg-surface shadow-panel-hover outline-none"
      >
        <div className="flex items-center justify-between gap-4 border-b border-rule px-5 py-4">
          <h2 id={titleId} className="font-display text-h2 font-semibold">
            {title}
          </h2>
          <Button variant="secondary" size="sm" onClick={onClose}>
            {closeLabel}
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto px-1 py-2">{children}</div>
      </div>
    </div>
  );
}
