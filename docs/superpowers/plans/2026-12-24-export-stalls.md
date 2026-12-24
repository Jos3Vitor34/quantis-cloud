# Status polls during a large export: plan

Design: `docs/superpowers/specs/2026-12-24-export-stalls-design.md`. Branch: `perf/export-stalls`.
Done in this session, without subagents.

**Constraints**: no change to the API, its contract, migrations, the exported file or the interface.

## 1. [x] The interval: `app/main.py`, `tests/integration/test_app.py`

- `THREAD_SWITCH_INTERVAL_SECONDS = 0.0005`, applied by `_lifespan` before it yields.
- Tests: inside the lifespan the interval is 0.5 ms; building the app alone leaves it as it was. A
  fixture puts the interpreter's own value back.

## 2. [x] Measure, before and after

Two images, `before` (`main`) and `after`. The heavy phase several times for each, side by side,
because the stall comes and goes; then the steady and saturation phases for the cost elsewhere. The
results go into the design doc.

## 3. [x] Build the samples once: `services/demo_seed.py`, `services/batch_anomaly_service.py`

Added after task 2 found it. A lock around the cached builder of each module; the test starts four
threads on an empty cache and counts the builds.

## 4. [x] The load run judges it: `load/limits.json`, `load/heavy.js`, `tests/unit/test_load_report.py`

- `poll_export_ms`: target 200 ms, ceiling 1,000 ms, at least 30 samples. Only if task 2 supports it.
- "Shown and never judged" stays a feature of the report, tested with a measure made for the test.

## 5. [x] `CLAUDE.md`

The export row in §6, the state of features 007 and 008, and the backlog lines this resolves.
