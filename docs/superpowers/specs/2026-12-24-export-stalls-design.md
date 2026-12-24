# Status polls during a large export: design

**Date**: 2026-12-24 · **Type**: user-directed, the export item of the `GEMINI.md` §6 backlog

Backend only: no change to the API, its contract, the database, the exported file or the interface.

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
  deployment, so the ceiling stays only if the measurements below leave a wide margin.

## Approaches

| Approach | Trade-off |
| :--- | :--- |
| **Shorter switch interval for the process** (chosen) | One line. More lock handovers while two threads compete, so the cost has to be measured in all three phases. |
| The same, only around the export | Leaves audits and uploads as they are, and still changes a process-wide number from inside a service. |
| Pauses in the grid writer | Covers only the loop that has them, not the reading of the source or the closing of the workbook. |
| A separate process for the export | No shared lock, but a second interpreter and a copy of the data do not fit in 1 GiB next to an audit. |

Turning the garbage collector off was measured on 2026-12-22 and did not remove the stalls.

## Out of scope

Making the export itself faster, and running more than one audit or export at a time.
