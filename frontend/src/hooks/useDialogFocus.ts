import { useEffect, useRef } from "react";
import type { RefObject } from "react";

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
 * What a modal dialog owes the keyboard: it takes the focus when it opens, keeps Tab inside,
 * closes on Escape and gives the focus back. Put the ref on the dialog, with `tabIndex={-1}`.
 */
export function useDialogFocus(open: boolean, onClose: () => void): RefObject<HTMLDivElement> {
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

  // After every render: the control that had the focus may have gone away with it, as when the
  // sign-in form gives way to the sign-up one, and the browser then leaves the focus on the body.
  useEffect(() => {
    if (open && document.activeElement === document.body) {
      dialogRef.current?.focus();
    }
  });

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

  return dialogRef;
}
