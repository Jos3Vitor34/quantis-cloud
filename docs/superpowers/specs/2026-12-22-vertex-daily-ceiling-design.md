# Daily ceiling on Vertex AI calls: design

**Date**: 2026-12-22 · **Type**: user-directed (no `tasks.md`) · **Status**: approved by the
user and by `agy` on 2026-12-22, with the four adjustments at the end.

## Problem

The repository is public since 2026-12-22 and links to a live demo that calls a paid model. Two
things limit the cost today, and neither is a ceiling:

- **Per-IP limits.** An address gets 10 reports and 10 batches an hour on each instance, so up to
  40 an hour across two. Each may take three attempts. More addresses mean more calls.
- **The $5 budget alert.** It sends an email. It does not stop anything.

Google offers no quota to lower either: Gemini models on Vertex AI run on shared capacity, with no
fixed limit per project.

## Goal

The project never makes more than a set number of Vertex AI attempts in a day, whoever asks and
from however many addresses. Past it, reports and batches still answer, from the deterministic
engine that already covers an outage.

Not goals: a fair share per visitor (the per-IP limits do that), a monthly total, a dashboard.

## The number

`VERTEX_DAILY_ATTEMPT_LIMIT`, **30** by default. An attempt is one request sent to the model; a
retry counts again, because a request that timed out may still be charged.

| | Per attempt | 30 a day |
| :--- | ---: | ---: |
| Full 8,192-token answer, ordinary prompt | about $0.07 | about $2 |
| The same, with the largest prompt a hostile file can cause | under $0.15 | under $4.50 |

These are estimates from the list price of `gemini-4-hydrogen` on the global endpoint ($1.50 per
million input tokens, $7.50 per million output tokens, thinking included). In the 30 days to
2026-12-22, production's request log suggests at most about four model calls on any day.

The ceiling bounds one day. A month at the ceiling every day would pass the $10 of Constitution VI,
so the budget alert still matters: it now arrives while the damage is a few dollars.

## Approaches

1. **A counter in PostgreSQL (recommended).** One row per UTC day, raised by a single conditional
   statement. It holds across both instances and across restarts. It costs a small table and one
   short query before each attempt.
2. **A counter in memory.** No table, but the API scales to zero, so the count would restart with
   every cold start. An attacker only has to wait for one.
3. **Count the reports and batches already stored.** No table either, but the hourly sweep deletes
   demo users with their work, and a regenerated report overwrites the last one. The count would
   miss most of what it should see.
4. **Let the budget alert turn the model off** (Pub/Sub and a function). A true money limit, but
   billing data arrives hours late, and it adds infrastructure to keep.

## Design

**Table** `vertex_daily_usage`: `usage_date DATE` (primary key), `attempts INTEGER NOT NULL`.
Migration `0005` only creates it, so the live revision is not affected. A year is 365 rows, so
nothing prunes it.

**Reservation**, before every attempt:

```sql
INSERT INTO vertex_daily_usage (usage_date, attempts) VALUES (:today, 1)
ON CONFLICT (usage_date) DO UPDATE SET attempts = vertex_daily_usage.attempts + 1
WHERE vertex_daily_usage.attempts < :limit
RETURNING attempts
```

A returned row is permission. No row means the ceiling is reached. PostgreSQL locks the row, so two
instances cannot both take the last one.

**Where it runs.** Both advisors get an optional `permit` callable and call it before each attempt.
Without permission they raise `DailyCeilingReachedError`, a subclass of `AdvisorUnavailableError`,
which already leads to the deterministic result. The advisors run in a worker thread, so `permit`
hands the query to the event loop and waits for it, on its own short session. A clean batch never
reaches the model, so it spends nothing.

**If the database cannot answer**, the attempt is refused. A guard on spending must fail closed.

**A saved AI report is kept.** Sample audits are shared by every demo visitor, and "regenerate"
overwrites the saved report. A regeneration that falls back, for any reason, returns the saved AI
report instead of replacing it with the deterministic one for everybody.

**What the visitor sees.** Nothing new: the existing note that the AI advisor was not used. No
change to the API contract, the frontend or the error codes.

**What the operator sees.** One warning in the log for each refused attempt, with the day and its limit.

## Tests

- The thirtieth attempt passes and the thirty-first is refused; the next UTC day starts at zero.
- Two real connections race for the last attempt and exactly one wins (`committed_db`).
- A retry spends a second attempt; a clean batch and a cached report spend none.
- At the ceiling: a report and a batch, synchronous and queued, come back complete from the
  deterministic engine, and a forced regeneration keeps a saved AI report.
- A database error refuses the attempt, and the request still succeeds.
- `VERTEX_AI_ENABLED=false` never touches the table.

## `agy`'s adjustments

1. **A limit of zero.** The insert branch of the statement above ignores its `WHERE`, so a limit of
   0 would still allow the first attempt of a day. Python refuses before the query. The setting
   accepts 0, which makes it a switch that stops the model.
2. **Table.** `attempts` defaults to 0 and is never negative. The table also has the usual
   `created_at` and `updated_at`, which show when the day started and when it hit the ceiling.
3. **Saved AI reports.** The open question is settled: they are kept on every kind of fallback, not
   only at the ceiling. The write is conditional in the database, so a slower fallback cannot
   replace an AI report another request saved meanwhile.
4. **Order and failure.** The reservation commits before the model is called. It comes after the
   "is it enabled" check and after the client is created, and outside the retry. The worker thread
   waits at most 5 seconds for it. The ceiling and a failed reservation log different warnings.

**Added by the builder**: a saved AI report that no longer fits the schema may be replaced by a
fallback. With the condition alone, it would block the cache and every visit would generate again.
