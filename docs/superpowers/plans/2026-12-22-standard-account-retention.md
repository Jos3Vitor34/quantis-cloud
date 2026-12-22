# Retention of standard accounts' data: plan

Rule: `specs/domain.md` §2.9 item 6 and §2.1 item 4, `specs/005-*/spec.md` US1 item 9 (by `agy`;
the user approved the bounds on 2026-12-22).

Why three bounds. Measured on a throwaway database with 1,000 findings each: an audit stores 0.26
to 0.61 MiB and a batch about 0.65 MiB, so an account at its cap (25 + 25) takes about 31 MiB.
Age alone does not stop a burst, and the cap per account does not stop many accounts: 16 of them
fill the 512 MiB of Neon Free, and one address may register 10 an hour. 200 + 200 for all
accounts together is about 250 MiB. In-flight rows and what arrives between two hourly sweeps
come on top.

- [x] 1. Settings (`STANDARD_DATA_RETENTION_DAYS`, `MAX_*_PER_USER`, `MAX_STANDARD_*_TOTAL`) and
      `.env.example`.
- [x] 2. `_prune_standard_accounts`: age, then per account, then in all; two new sweep counters.
- [x] 3. The notice on the sign-up page and in the sign-up modal, in both languages; a backend test
      ties its numbers to the defaults.
- [x] 4. Full suites, the forms at 390 px, and a sweep over a full database.
- [x] 5. After the deployment: the hourly sweep logs `deleted_audit_jobs` and
      `deleted_batch_evaluations`. First sweep with the rule, 2026-12-22 23:00 UTC: both 0 (nothing
      was past the bounds), and 2 expired demo users deleted.
