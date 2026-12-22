# Abuse and cost limits: plan

Design: `docs/superpowers/specs/2026-12-22-abuse-and-cost-limits-design.md`. Each task goes
contract first where there is one, then a failing test, then the code.

- [x] 1. Declare the `429` of `POST /auth/refresh` in the canonical contract and its five copies;
      `REFRESH_RATE_LIMIT_PER_HOUR` (60).
- [x] 2. `AUDIT_EXPORT_RATE_LIMITED`: contract, `AUDIT_EXPORT_RATE_LIMIT_PER_HOUR` (10), wording in
      both languages; `GCS_SIGNED_URL_EXPIRE_SECONDS` 900 to 60.
- [x] 3. `force=true` returns the saved AI report of a shared sample, also when it was saved while
      the request waited for its slot; the page hides the button.
- [x] 4. Actions pinned to commits; `cd.yml` states the flags that bound the cost.
- [x] 5. nginx `server_tokens` and `Permissions-Policy`; `.gitignore`.
- [x] 6. Full suites, the e2e tour on the built image, and both loops replayed against a live API:
      100 renewals gave 60 `200` and 40 `429`; 15 exports gave 10 and 5; signing out still worked.
- [ ] 7. `agy` reviews the contract, `domain.md` and 003 amendments.
- [x] 8. After the deployment: neither service has a `candidate-*` tag, `quantis-web` answers with
      `Permissions-Policy`, and an export downloads in production.
