# Session notices, drawer focus and phone width — plan

Design: `docs/superpowers/specs/2026-12-24-session-notices-and-drawer-design.md`.
Branch: `fix/session-notices-and-drawer`. Each step is a failing test (Red), then the code (Green).

1. [ ] B5: `e2e/demo.spec.ts` measures both sample audits at 390 px; `index.css`,
   `ExecutiveReportPanel.tsx`.
2. [ ] B4: `tests/uiPrimitives.test.tsx`; `components/ui/SlideOver.tsx`.
3. [ ] B2: `tests/authApi.test.ts`, `tests/AccountSecurityPanel.test.tsx`; `services/authApi.ts`,
   the error kind in both dictionaries.
4. [ ] B1: `tests/AuthFlow.test.tsx`, `tests/AuthPagesPtBR.test.tsx`; `context/AuthContext.tsx`,
   `components/AuthModal.tsx`, the notices in both dictionaries.
5. [ ] B3: `tests/AccountSecurityPanel.test.tsx`; `hooks/usePasswordChange.ts`,
   `components/AccountSecurityPanel.tsx`, `pages/WorkspacePage.tsx`.
6. [ ] Lint, `tsc`, Vitest, the end-to-end test against the nginx image, a look in a real browser.
7. [ ] `CLAUDE.md`: a row in §6, the resolved item out of §8.
