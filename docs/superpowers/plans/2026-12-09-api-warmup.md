# API warm-up on page load + docs sync — plan

Design: `docs/superpowers/specs/2026-12-09-api-warmup-design.md`. Branch: `feat/api-warmup-and-docs-sync`.

1. [ ] Red: `frontend/tests/warmUpApi.test.ts` (URL, `GET`, no `Authorization`; resolves on 503 and
   on a network failure). Commit the failing test.
2. [ ] Green: `frontend/src/services/warmUpApi.ts`; call it once in `main.tsx`; Playwright checks
   that loading `/` sends the health request. Run lint, `tsc`, Vitest.
3. [ ] Docs: `CLAUDE.md` §6 and `GEMINI.md` record feature 006 as merged (PR #32) and the warm-up;
   README mentions it next to the live demo.
4. [ ] Open a PR to `main`.
