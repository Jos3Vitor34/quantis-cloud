# Status polls during a large export: design

**Date**: 2026-12-24 · **Type**: user-directed, the export item of the `GEMINI.md` §6 backlog ·
**Status**: approved on 2026-12-24, with the review of `agy`

Backend only: no change to the API, its contract, the database, the exported file or the interface.

**Result**: during a 100,000-row export the p95 of the other users' polls went from 784 to 4,484 ms
down to 20 to 63 ms. The change also brought out an older defect, fixed here too: the demo samples
were built once per waiting visitor (see "Found on the way").

## Problem

While a 100,000-row export is written, the status polls of the other users on that instance can wait
for seconds. The writer is pure Python in a worker thread, so it holds the interpreter lock. Each
time the event loop gives the lock up, for a socket call for example, it waits up to Python's switch
interval (5 ms) to get it back, and one poll does so many times. The cause was measured on
2026-12-22 (`2026-12-22-load-and-integration-tests-design.md`).

It comes and goes. In 14 load runs of the CI from before this change, the p95 of those polls was 141
to 267 ms nine times and 1.3 to 5.4 s five times, with one poll of 6.5 s.

## Decision

The API sets `sys.setswitchinterval(0.0005)` when it starts, in the lifespan of `app/main.py`. A
waiting thread then asks for the lock after 0.5 ms instead of 5 ms.

- For the whole process, not only during an export: audits and uploads are parsed in worker threads
  too, and the interval is one number per interpreter anyway.
- In the lifespan, not on import: tests and scripts that import the app keep Python's default.
- A constant, not a setting: nobody has a reason to change it per environment.
- The load run starts judging these polls, with the limits of the polls during the audit (p95 of
  200 ms as the target, 1,000 ms as the ceiling, at least 30 samples). Until now it only showed
  them, because a limit would have failed by chance. A red load run on `main` also holds back the
  deployment, so the ceiling was set only after the measurements below left a wide margin.
- The sample audits and batches are built by one thread at a time (`_building_samples`).

## Approaches

| Approach | Trade-off |
| :--- | :--- |
| **Shorter switch interval for the process** (chosen) | One line. More lock handovers while two threads compete, so the cost has to be measured in all three phases. |
| The same, only around the export | Leaves audits and uploads as they are, and still changes a process-wide number from inside a service. |
| Pauses in the grid writer | Covers only the loop that has them, not the reading of the source or the closing of the workbook. |
| A separate process for the export | No shared lock, but a second interpreter and a copy of the data do not fit in 1 GiB next to an audit. |

Turning the garbage collector off was measured on 2026-12-22 and did not remove the stalls.

## Measured

All on 2026-12-24, on a 24-core machine, each API in its own container of 1 GiB and 1 CPU. Times in ms.

**Heavy phase**, five runs of each version side by side:

| | 5 ms (before) | 0.5 ms |
| :--- | :--- | :--- |
| Polls during the export, p95 | 784, 891, 1,681, 2,550, 4,484 | 20, 21, 27, 41, 63 |
| Slowest of those polls | 5,415 | 164 |
| Polls during the audit, p95 | 92 to 186 | 36 to 86 |
| 100,000-row audit, mean | 11,623 | 11,383 |
| 100,000-row export, mean | 17,675 | 17,842 (0.9% more) |

**Final code**, one run at a time, so not comparable with the table above: p95 of the polls during
the export 16, 18 and 38 ms, the slowest 123 ms; steady polls with a p99 of 10 and 28 ms; the
saturation phase passed.

## Found on the way: the samples were built once per visitor

The first steady runs with 0.5 ms were worse in 2 of 6: a p99 of 1.6 s, against at most 351 ms
before. It was always one pause, at the first burst after the API started on an empty database.

`_sample_rows` generates and audits the demo spreadsheets when they are not in the database yet. It
had `functools.cache`, which does not stop simultaneous first calls from each doing the work, and
each caller held a database connection meanwhile. With 5 ms the first build usually ended before the
next request got in; with 0.5 ms up to seven builds ran at once and took the pool's 15 connections.
The defect was there before: it needs an empty database, or a new `SAMPLE_SEED_VERSION`, and a burst
of visitors.

A lock around the cached function fixes it. The waiting threads sleep until the one build is
done. Slowest poll of the first burst, five short runs each:

| | 5 ms | 0.5 ms |
| :--- | :--- | :--- |
| Before the lock | 117 to 185 | 146, 378, 1,122, 1,203, 2,200 |
| With the lock | 122 to 156 | 120 to 174 |

## Out of scope

Making the export itself faster, and running more than one audit or export at a time.
