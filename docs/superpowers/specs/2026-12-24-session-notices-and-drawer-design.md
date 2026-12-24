# Session notices, drawer focus and phone width — design

**Date**: 2026-12-24 · **Type**: user-directed fixes left over from feature 008 (no `tasks.md`)

Frontend only: no change to the API, its contract or `specs/`.

## B1. Say why the session ended

**Problem.** When another device changes the password or signs out everywhere, this one lands on
the sign-in form with no explanation.

**Decision.** `AuthContext` keeps `sessionEnd`, set when the server refuses the session and
cleared by a new session or a sign-out the user asked for. The sign-in form shows it:

| Reason | When | What it says |
| :--- | :--- | :--- |
| `revoked` | 401 `AUTH_TOKEN_REVOKED`, on a request or on the renewal | what usually causes it, and what to do if it was not you |
| `ended` | any other refused renewal | the session has ended (closes the "session-expired notice" backlog item) |
| `password_unconfirmed` | the session ends after B2's lost answer | try the new password first, then the old one |

- The text says "usually": a refresh whose answer was lost also ends as `AUTH_TOKEN_REVOKED`, with
  no other device involved.
- It lives in memory, not in the router's state, which would show it again after a reload.
- Demo sessions keep today's behaviour: they have no password to change.

## B2. A password change whose answer is lost

**Problem.** After a timeout the panel says "Unable to reach the server… try again", but the server
may already have changed the password and revoked this device's tokens.

**Decision.** `authApi.changePassword` turns every failure that does not prove a refusal into the
error kind `password_change_unconfirmed`: no answer, a 5xx, or a 200 whose body cannot be read. A
4xx is a refusal and keeps its own text. A renewal that fails *before* the change is sent is not
converted: nothing was asked of the server yet.

**Not chosen**: asking `/auth/me` afterwards. The server may still be working when the browser gives
up, so a 200 would not prove that the password stayed.

## B3. The panel closed during the change

**Problem.** The outcome lives in the form, and closing the drawer unmounts it.

**Decision.** The attempt moves up to `WorkspacePage` (`hooks/usePasswordChange.ts`). While the
drawer is closed, its outcome shows under the header, which is sticky, until it is dismissed. A
drawer opened again shows the same attempt, still running or finished. Closing a drawer that already
showed the outcome drops it.

**Not chosen**: refusing to close the drawer, which would hold the user for up to 15 s; opening it
again by itself, which would take the focus from whatever they are doing.

## B4. Tab leaves the drawer

**Decision.** `SlideOver` handles Tab in the key listener it already has: from the last control to
the first, from the first (or the dialog itself) to the last with Shift, and back in from outside.
**Not chosen**: a native `<dialog>`, which is a larger change to a component with three users.

## B5. Horizontal scroll at 390 px

**Cause.** The executive summary names the file. `FY2026_Travel_Expense_Reimbursements.csv` has no
place to break, and it sits in a flex item, which does not shrink below its longest word: 5 px too
wide at 390 px, 35 px at 360 px. The end-to-end test measured only the batches. With a long file
name and long column names the page grew by 491 px, also through the pattern text, the key-column
line and the Benford note.

**Decision.** `overflow-wrap: break-word` on `body`, which every text inherits, plus `min-w-0` on
that flex item. `break-word`, unlike `anywhere`, does not change min-content sizes, so table columns
keep their widths and go on scrolling in their own region. The end-to-end test now measures both
sample audits too.

## Verification

Vitest for B1–B4 (English and Portuguese), Playwright for B5, and a real browser for the drawer's
tab order.
