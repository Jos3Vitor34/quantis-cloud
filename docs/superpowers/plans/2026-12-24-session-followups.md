# Session follow-ups — plan

Design: `docs/superpowers/specs/2026-12-24-session-followups-design.md`.
Branch: `fix/dialog-focus-and-session-followups`. Each step is a failing test (Red), then the code.

1. [x] Sign-out everywhere: `tests/AccountSecurityPanel.test.tsx`; `hooks/useAttempt.ts` in place of
   `usePasswordChange.ts`, `components/AccountSecurityPanel.tsx`, `pages/WorkspacePage.tsx`, copy.
2. [x] Dialog focus: `tests/AuthModalFocus.test.tsx`; `hooks/useDialogFocus.ts`,
   `components/ui/SlideOver.tsx`, `components/AuthModal.tsx`.
3. [x] Ended demo: `tests/sessionEnd.test.tsx`; `context/AuthContext.tsx`, `pages/LoginPage.tsx`,
   `pages/WorkspacePage.tsx`, `components/AuthModal.tsx`, copy.
4. [x] Lint, `tsc`, Vitest, end-to-end against the nginx image, a real browser.
5. [x] `CLAUDE.md`: the row in §6.
