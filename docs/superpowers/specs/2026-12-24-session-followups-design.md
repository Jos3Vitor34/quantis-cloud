# Session follow-ups: sign-out everywhere, sign-in dialog, ended demo — design

**Date**: 2026-12-24 · **Type**: user-directed, the three leftovers of
`2026-12-24-session-notices-and-drawer`, with the priorities of its review

Frontend only: no change to the API, its contract or `specs/`.

## 1. A failed "Sign out of all devices" with the panel closed

**Problem.** The error lives in the panel. Closed meanwhile, nothing says that the other devices
are still signed in, and the user believes that they are out.

**Decision.** The attempt moves up to `WorkspacePage`, as the password change did. Both have the
same shape, so `usePasswordChange` becomes `useAttempt(action)` and serves the two. The failure shows
under the header until it is dismissed, starting with what matters: "Your other devices may still be
signed in." It says "may" because a lost answer does not prove that the server did nothing.

The page leaves without the sign-in form while the attempt runs and once it has worked. It still
does not look at `sessionEnd` for that: a request refused during the user's own sign-out would blame
another device (`sessionEnd.test.tsx`).

## 2. Focus in the sign-in dialog

**Problem.** `AuthModal` does not take the focus, Tab leaves it, and closing it loses the place.

**Decision.** The drawer's behaviour moves to `hooks/useDialogFocus.ts` and both use it: take the
focus on opening, keep Tab inside, close on Escape, give the focus back. The focus goes to the dialog
itself, not to the e-mail field, so a phone does not open its keyboard over the notice. The dialog
also takes it back when the control that had it goes away, as when switching to the sign-up form.

## 3. An ended demo session

**Problem.** The visitor lands on a form that asks for a password they never had.

**Decision.** `SessionEnd` gains `demo_ended`. The landing page opens without the form and says, over
the button that starts a demo, that the last one ended and that a new one can be started. It is not
called `demo_expired`: a demo account the sweep has deleted is refused with another code, and for the
visitor it is the same thing.

## Verification

Vitest in English and Portuguese, the end-to-end test against the nginx image, and a real browser for
the tab order and for the three notices.
