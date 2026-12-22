# Load and concurrency tests — design

**Date**: 2026-12-22 · **Type**: user-directed (step 2 of the 2026-12-22 audit; no `tasks.md`)
· **Status**: approved on 2026-12-22, with `agy`'s adjustments and the four points under "After the
review"

## Problem

The specs promise response times and "no lost job", but no test checks either with several users at
once. The existing integration tests share one database connection that is rolled back, so they
cannot see two workers racing for a job or requests competing for the connection pool. Only the
refresh and logout tests use several real connections.

The goal is to show that one API instance of the production size (1 GiB, 1 CPU) serves several
users at once without errors, lost work or running out of memory, and to keep it that way.

**Not a goal**: certifying latency. A GitHub runner with a local PostgreSQL is not Cloud Run with
Neon, so its timings are a trend, not a service level.

**Would be a failure**: a check that turns red from runner noise, or one that stays green because
nothing ran.

## Decided with the user

- k6 in a container, its image tag pinned (never `latest`).
- Latency targets only warn. The build fails on a 5xx, a lost job, an out-of-memory kill, or a
  generous ceiling: 5× the target for quick responses, 3× for the 100,000-row audit.
- The API container runs with `--memory=1g --memory-swap=1g --cpus=1`, and `OOMKilled` is checked
  at the end.
- An intended 429 is told apart from an error.
- The 100,000-row file is generated before k6 starts and mounted into its container.
- Concurrency tests go into the existing `pytest` suite.
- Local and CI only. Out of scope: Cloud Tasks, Cloud Storage, Vertex AI and timings on Cloud Run.

Everything else below is the builder's proposal.

## Approaches considered

- **k6 in a container (chosen)**: percentiles, limits that fail the run and a JSON summary are
  built in; nothing is installed on the host or added to the API's dependencies. The scenarios are
  JavaScript, outside `mypy` and `ruff`.
- **Locust**: scenarios in Python, but the limits are hand-written and Smart App Control may block
  its compiled `gevent` on the Windows host.
- **Own `httpx` script**: no new tool, but a load generator and percentile code to maintain.

## 1. The load run

One command, the same locally and in CI: `python -m scripts.load_test --image <api image>`, from
`backend/`.

| File | Role |
| :--- | :--- |
| `backend/scripts/load_test.py` | starts the containers, runs the phases, always cleans up |
| `backend/scripts/load_fixtures.py` | writes the input files from a fixed seed |
| `backend/scripts/load_report.py` | turns the k6 summaries and the container's state into the verdict |
| `backend/scripts/load_changes.py` | tells the CI job whether a pull request needs the run |
| `backend/load/{steady,heavy,saturation}.js`, `lib/client.js` | the k6 scenarios |
| `backend/load/limits.json` | the phase settings k6 reads, and every target and ceiling the report judges by |

The runner uses its own Docker network, its own `postgres:16-alpine` (no published port, so the
development and test databases are never touched) and `grafana/k6:2.4.0`. It applies the migrations
with the API image, as `cd.yml` does, and writes the input files inside that image too, so the host
needs only Python and Docker. It removes only the containers, network and volumes it created.

**API container**

- Flags: `--memory=1g --memory-swap=1g --cpus=1`.
- `/tmp` is a `tmpfs`, as on Cloud Run, so spooled uploads count towards the 1 GiB.
- `LOCAL_UPLOAD_DIR` (`/tmp/uploads`) is a disk volume. In production those files live in Cloud
  Storage; in memory they would pile up during the run and cause a false out-of-memory kill. It is
  a new named volume on every run: Docker gives it the owner and mode of the image's own
  `/tmp/uploads` (`quantis`, 0700), also under the `tmpfs`.
- `ENV=local`, `VERTEX_AI_ENABLED=false`, a random JWT secret.
- The six hourly or per-minute budgets per IP are raised, since all the traffic has one IP. Slots
  and timeouts keep their production values.

**Input files** (not committed)

- `ledger_100k.xlsx`: 100,000 rows and about 10 columns. XLSX is the heavier format.
- `ledger_2mb.csv`: about 2 MiB in 5,000 rows, over the 1 MiB "large body" line and within the demo
  tier.
- `batch_1000.json`: 1,000 transactions, about 165 KB. `batch_large.json`: the same with long
  descriptions, over the 256 KiB "large body" line of the batch route.
- The small upload is the committed `sample_data/demo_ledger_anomalies.csv` (12 findings).

**Phases**, one after the other against the same API container; about 3 minutes in total

| Phase | Traffic | A 429 is |
| :--- | :--- | :--- |
| Steady | 20 demo users for 60 s: upload, poll every 1.5 s like the web app, read the findings, read the report twice, queue a batch | an error |
| Heavy | a standard user audits and exports the 100,000-row workbook while 10 users keep polling | an error |
| Saturation | 80 users sign in to the demo at once, then send large uploads and `sync=true` batches, or poll. 80 is Cloud Run's default concurrency per instance, which `cd.yml` keeps | expected, by the rule below |

Sessions for the first two phases are opened one at a time before the clock starts, so they never
wait for an Argon2id slot.

The first read of a report generates it and the second comes from the cache, so the two carry
different k6 metrics and only the second counts towards the cached-report limit. The export request
sets `timeout: "120s"`: k6 gives up after 60 s by default, before the 90 s ceiling.

## 2. Intended limits and real errors

In the saturation phase a 429 counts as **expected** only when the route, the `error_code` and
`Retry-After: 5` all match a row:

| Protection | Route | `error_code` |
| :--- | :--- | :--- |
| Argon2id, 2 slots, 2 s wait | `POST /auth/demo` | `AUTH_RATE_LIMITED` |
| Large upload bodies, 3 slots | `POST /audits` | `AUDIT_RATE_LIMITED` |
| Large batch bodies, 1 slot; `sync=true` batches, 2 slots, 15 s wait | `POST /batches` | `BATCH_EVALUATION_RATE_LIMITED` |

- The client then waits `Retry-After` plus up to 1 s and tries again, at most 10 times. One that
  never gets in is **starved**, and that fails the run.
- Any other 429 fails the run. A spent per-IP budget shares two of these codes, but its
  `Retry-After` is the rest of the window; for the demo route the code differs too
  (`AUTH_DEMO_RATE_LIMITED`).
- Expected 429s are counted per protection and shown in the report. None is required: whether a
  slot fills up depends on timing, and the existing tests already prove each limit.

## 3. Verdict

**Targets and ceilings**

| Measure | Phase | Target: warns | Ceiling: fails | Target from |
| :--- | :--- | :--- | :--- | :--- |
| Job status, p95 | steady, and during the 100k audit (not its export, see section 6) | 200 ms | 1 s | 002 SC-003 |
| Upload or queued batch accepted, p95 | steady | 500 ms | 2.5 s | 004 SC-003 |
| Cached executive report (second read), p95 | steady | 150 ms | 750 ms | 003 SC-001 |
| 100,000-row audit (`completed_at − created_at`) | heavy | 45 s | 135 s | 002 SC-002 |
| 100,000-row export | heavy | 30 s | 90 s | 003 SC-003 |

**Always fails the run**

- a 5xx, a dropped connection, or any response the scenario did not expect;
- a lost job: accepted, but not finished by its deadline, or gone. The spec's 99.9% becomes 100%
  here, because a run has fewer than 1,000 jobs;
- a job that ends `FAILED` or with the wrong number of findings, since every file is valid;
- a starved client;
- `OOMKilled`, or an API container that is no longer running;
- too few samples, or a missing summary. k6 passes a latency limit that has no samples, so each
  phase also has a minimum number of finished jobs and requests.

The report shows p50, p95, p99 and maximum, the expected 429s and the peak container memory (shown,
never judged: it includes reclaimable file cache). It goes to the terminal and, in CI, to
`GITHUB_STEP_SUMMARY`, with one `::warning::` per missed target. Exit status: 0 passed, 1 a check
failed, 2 the run could not start.

## 4. CI

A new `load` job in `ci.yml`, beside the others, with `timeout-minutes: 15`.

- **What "blocks" means here.** The repository is private on GitHub Free, which has no branch
  protection: a red check does not disable the merge button. What does stop is the deploy, because
  `cd.yml` runs only after a successful CI run on `main`. So the job runs on pull requests and on
  `main`.
- **Pull requests** skip the load run, with a visible notice, unless `backend/**`, `sample_data/**`
  or `ci.yml` changed. The job checks out the merge commit with `fetch-depth: 2` and compares it
  with its first parent, the base branch, so no event field is needed. If that comparison fails for
  any reason, the load run happens.
- **`main` always runs it.** A filter there would open a hole: when a backend push fails, or is
  cancelled by the next push (`cancel-in-progress`; it happened twice on 2026-12-07), a later
  docs-only push would skip the load run, pass CI and deploy that backend change untested.
- **Minutes.** December had used about 1,080 of the plan's 2,000 Actions minutes by the 22nd. Goal:
  6 minutes or less per run. On `main` that is about
  150 minutes for a month like December (25 pushes by the 22nd).
- The k6 tag is a constant in the runner that Dependabot does not see; it is moved by hand.

## 5. Concurrency tests (`backend/tests/integration/test_concurrency.py`)

They run the real app on its real connection pool against `quantis_test`, with commits, and empty
the tables afterwards. The `committed_db` fixture moves from `test_auth_sessions.py` to
`conftest.py`, but it has no pool (`NullPool`), so it only prepares and inspects rows. The app and
its workers use `get_engine()`, created and disposed of inside each test's event loop.

1. The same audit job delivered to two workers at once runs once; its findings are stored once.
2. The same for a queued batch.
3. A sweep during a running audit leaves it alone.
4. A sweep that has already failed an overdue job is not overruled by its late worker, whether the
   worker finishes or fails. For audits and batches: the sweep's `error_message` and `completed_at`
   stay, and no findings are stored (see below).
5. A sweep that deletes a demo user during their audit: the worker ends cleanly and leaves neither
   rows nor files.
6. Ten users upload different ledgers at once: each sees only their own job with their own
   findings, and a 404 for the others'.
7. Forty requests at once on the app's pool all succeed. The test first asserts that the pool is
   the real one, 5 connections plus 10 overflow.
8. An audit whose result was committed keeps `COMPLETED` and its file when the worker then fails or
   is cancelled (see below).

### Decided: the first final state wins

The sweep marks an overdue job `FAILED` and deletes its file. If the worker is still alive,
`_complete` updates the row by id alone: the job turns `COMPLETED` without its source file, and the
export comes out without the dataset grid. Batches are updated the same way. Reproduced for audits
on 2026-12-22. It is unlikely: a job must run for 30 minutes, a batch for 15.

`agy`'s ruling (2026-12-22): the first final state stays, with no contract or schema change.

- `_complete` and `_fail` write only while the row is `PROCESSING` (`RUNNING` for a batch).
- `_complete` runs its `UPDATE ... RETURNING id` first, which locks the row until the commit. With
  no row back it stores no findings, logs it and returns `False`, and the worker removes the file.
  This also covers case 5, where the row is gone.
- The rule is in `specs/domain.md` §2.9 (item 5) and in the 005 spec (US1, scenario 8).

### After the review: four points, approved by `agy`

1. **The guard alone would lose a file.** If the worker fails or is cancelled just after the result
   was committed, `_fail` now rightly changes nothing, but the worker still deletes the upload. That
   leaves a `COMPLETED` job without its file, the state this fix removes (reproduced with a guarded
   `_fail`; today the job turns `FAILED` instead). So the worker keeps the upload when the row is
   `COMPLETED`, or when its state cannot be read; the sweep deletes the file of a job it recovers.
   Batches need nothing: their payload is not used after the evaluation.
2. **A third writer breaks the same rule.** When Cloud Tasks creates the task but its reply is lost,
   `fail_undispatched_job` marks a job `FAILED` and deletes its file even if the worker has already
   finished it (reproduced). `fail_undispatched_batch` is written the same way. Proposal: both write
   only while the row is `PENDING` (`QUEUED`), and otherwise return the row as it is.
3. **The upload volume stays at `/tmp/uploads`.** The review suggested `/var/lib/quantis-uploads` to
   avoid a root-owned mount point. Tested with the API image as the `quantis` user: the nested
   volume is writable, while a new volume at the other path is owned by root and fails with
   `PermissionError` unless a root container prepares it first.
4. **The changed-files filter applies to pull requests only**; `main` always runs the load job, for
   the reason given in section 4.

Any other defect the tests find: a Red test and its fix in this branch when the specs already settle
the behaviour; otherwise it is reported first.

## 6. How the checks are checked

- Unit tests, without Docker: the verdict for each failure above, the container flags, the pinned
  k6 tag, the fixtures (same seed, same content; within the tier limits) and the CI job.
- Each blocking check is seen failing once for real, for example a run with less memory for
  `OOMKilled`. The results are recorded here.
- Three passes in a row, locally and in CI, before the pull request is ready. If a p95 sits above
  half its ceiling, the number of users goes down; the ceiling does not go up.

**Every blocking check, seen failing** (2026-12-22, one planted defect per run, exit status 1 each)

| Planted | Reported |
| :--- | :--- |
| 200 MiB of memory | `OOMKilled` |
| PostgreSQL stopped during the steady phase | 20 server errors |
| API container killed during the steady phase | 20 dropped connections; container stopped (137); next phase skipped |
| Production budgets of 10 uploads and 10 batches per hour | 20 unexpected responses: their 429 is not the short one |
| Demo tier cut to 1,000 rows | 20 failed jobs |
| 2 s to finish the 100,000-row audit | 1 lost job |
| One finding too many expected | 20 jobs with the wrong number of findings |
| No retry after an expected 429 | 71 starved clients |
| A typo in a scenario | 20 errors in the scenario itself |
| A wrong path in k6's `setup` | no summary |
| 10 s of steady traffic instead of 60 | too few jobs and samples |
| Ceilings of 1 ms | three measures over their ceiling |

**Three complete passes**, side by side on a 24-core machine, all with exit status 0 (p95, in ms)

| Measure | Target | Ceiling | Passes |
| :--- | ---: | ---: | :--- |
| Job status, steady | 200 | 1,000 | 14, 13, 18 |
| Upload or queued batch accepted | 500 | 2,500 | 28, 17, 44 |
| Cached executive report | 150 | 750 | 12, 10, 15 |
| Job status during the 100,000-row audit | 200 | 1,000 | 120, 121, 153 |
| 100,000-row audit | 45,000 | 135,000 | 10,054, 10,310, 10,032 |
| 100,000-row export | 30,000 | 90,000 | 15,218, 15,320, 14,943 |

Each pass finished 841 jobs and met 138 to 153 expected 429s. Peak memory was 494 to 526 MiB.

**Found: polling stalls during a large export.** While the workbook is being written, status polls
of other users sometimes wait 1 to 3.4 s. Over repeated runs their p95 went from 102 to 3,182 ms,
and three pollers saw it as well as ten, so fewer users would not settle it. No spec sets a time for
polls during an export, so the report shows them without a limit. A limit there would turn red by
chance.

**The cause: handing over the interpreter lock.** `_write_data` runs about 5 s of pure Python in the
worker thread. Each time the event loop gives up the lock, for a socket call for example, it waits
up to Python's switch interval (5 ms) to get it back, and one poll does so many times. Measured on
2026-12-22 with the heavy phase, several runs side by side (p95 of the polls during the export, ms):

| API container | As shipped | Garbage collector off | Switch interval 0.5 ms |
| :--- | :--- | :--- | :--- |
| Unchanged code | 136, 146, 292, 1,377, 1,481, 1,551, 3,182 | 80, 93, 166 | 21, 29, 74, 109 |
| With a recorder that wakes the loop every 20 ms | 1,743, 2,517, 2,550 | 1,152, 1,853, 2,974 | 32, 50, 121 |

- With the shorter interval no poll during the export took more than 189 ms, and the audit and the
  export took as long as before.
- `agy`'s review named the collector's full passes. They are real but smaller: 9 or 10 per export,
  up to 183 ms each, nearly all while the source is read and none while the grid is written. With
  the collector off, stalls of 1.8 to 3.5 s remain in all three runs with the recorder; the three
  without it had none over 0.6 s, too few to tell, since unchanged code also has such runs. So
  writing the grid row by row should remove those passes, but not the stalls (not tried).
- `agy`'s decision (2026-12-22): the exporter stays as it is in this pull request.

## Left to the builder

The shape of the generated data, how the summaries leave the k6 container, per-job deadlines, the
minimum sample counts (set from the first runs), and the short additions to `README.md` (both
languages) and `CLAUDE.md`.
