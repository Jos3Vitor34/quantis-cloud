import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";

import { Button } from "./Button";

export interface SlideOverProps {
  open: boolean;
  title: string;
  closeLabel: string;
  onClose: () => void;
  children: ReactNode;
}

const TABBABLE =
  'a[href], button:not([disabled]), input:not([disabled], [hidden], [type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Sends Tab from the last control to the first (Shift+Tab the other way), and in from outside. */
function keepTabInside(event: KeyboardEvent, dialog: HTMLElement): void {
  const controls = [...dialog.querySelectorAll<HTMLElement>(TABBABLE)];
  const [first, last] = [controls[0], controls.at(-1)];
  const active = document.activeElement;
  const leaving = event.shiftKey
    ? active === first || active === dialog
    : active === last;
  if (leaving || !dialog.contains(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first)?.focus();
  }
}

/**
 * Accessible slide-over drawer for secondary workflows (+ New audit, + New batch, account
 * security), keeping the workspace rail focused on switching between processed items. It takes
 * the focus when it opens, keeps Tab inside, and gives the focus back when it closes.
 */
export function SlideOver({ open, title, closeLabel, onClose, children }: SlideOverProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const opener = document.activeElement;
    dialogRef.current?.focus();
    return () => {
      if (opener instanceof HTMLElement) {
        opener.focus();
      }
    };
  }, [open]);

  useEffect(() => {
    if (!open) {
      return;
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      } else if (event.key === "Tab" && dialogRef.current !== null) {
        keepTabInside(event, dialogRef.current);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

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
