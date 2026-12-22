# Abuse and cost limits after going public: design

**Date**: 2026-12-22 · **Type**: user-directed (no `tasks.md`) · **Source**: `agy`'s security sweep
of 2026-12-22, which the user asked the builder to carry out.

## Checked before building

`agy`'s sweep read an older checkout. These findings were already closed on `main` and live:

| Finding | State on 2026-12-22 |
| :--- | :--- |
| No daily ceiling on Vertex AI in production | Live since PR #46; the running image is `6896381` |
| `permit=vertex_permit(settings)` removed from the batch worker | Present at all three call sites; the working tree was clean |
| The candidate tag cleanup is not on `main` | Merged in PR #45; neither service has a tag |
| Identity provider condition to be confirmed | Accepts only this repository's `refs/heads/main` |

## Built here

1. **`POST /auth/refresh`: 60 an hour per address**, `429 AUTH_RATE_LIMITED`. Each renewal inserts a
   row that stays seven days, and nothing limited it: one demo session in a loop could fill the
   database. A page renews about four times an hour. `agy` suggested 30; 60 leaves room for fifteen
   visitors behind one office address and still ends the attack.
2. **`GET /audits/{job_id}/export`: 10 an hour per address**, `429 AUDIT_EXPORT_RATE_LIMITED`. Counted
   after authentication, so the 401 that makes the page renew its session costs nothing. A new code,
   because the text of `AUDIT_RATE_LIMITED` is about uploads.
3. **Signed download URLs last 60 seconds**, not 900. The page starts the download as soon as it has
   the URL, and storage checks the expiry only when a download starts.
4. **`force=true` does not replace the AI report of a shared sample.** The saved report is returned
   and the cached workbook stays. A sample that only has a deterministic report can still be
   regenerated, so it can get its AI report later. The page hides "Regenerate" where it would do
   nothing. This changes the 003 clarification that let demo users regenerate samples.
5. **Actions pinned to commit SHAs**, with the release in a comment, which Dependabot keeps current.
6. **`cd.yml` states** `--cpu-throttling` on both services, and `--memory=256Mi --cpu=1 --timeout=15`
   on the web one, so a change made by hand does not survive the next deployment.
7. **nginx**: `server_tokens off` and a `Permissions-Policy` header.
8. **`.gitignore`**: `.claude/*.local.json`.

## Not built, and why

- **A limit on `/auth/logout`.** It never inserts a row. The page signs out locally whatever the
  server answers, so a 429 would leave the refresh token valid while the visitor believes it is not.
- **A lower Vertex AI quota.** Google sets no per-project quota for these Gemini models (see the
  daily ceiling's design). The ceiling is the limit.
- **`MAX_UPLOAD_BYTES_STANDARD=10485760` in production.** The page and the contract both say 25 MB.
- **`--max-instances=1` on the API.** Constitution VI names 2, and the load run showed one large export
  stalling every other visitor of its instance.

## What this does not stop

These limits are per address and in memory, so many addresses, or a cold start, still get past them.
Within its 60 seconds a signed URL can be downloaded any number of times. Only a budget that turns
billing off is a hard limit, and it takes the site down with it.
