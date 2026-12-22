# Daily ceiling on Vertex AI calls: plan

Design: `docs/superpowers/specs/2026-12-22-vertex-daily-ceiling-design.md`. Rules: `specs/domain.md`
sections 2.5, 2.7 and 2.10. Branch: `feat/vertex-daily-ceiling`. Each step is Red, then Green.

1. [ ] Setting `VERTEX_DAILY_ATTEMPT_LIMIT: int` (30, `ge=0`) in `core/config.py` and `.env.example`.
2. [ ] `models/vertex_usage.py` (`VertexDailyUsage`) and migration `0005_vertex_daily_usage`, which
   only creates the table. Tests: migrated schema and CHECK equal the model.
3. [ ] `services/vertex_usage_service.py`:
   `async reserve_vertex_attempt(limit, *, now=utcnow) -> bool` and
   `vertex_permit(settings, *, timeout=5.0) -> Callable[[], bool]`, which the worker thread calls.
   Tests: the last attempt and the one after it, a new UTC day, limit 0 without a query, races on
   real connections (last attempt, first row of the day), database error, timeout, closed loop.
4. [ ] Both advisors take `permit` and ask it before each attempt; `DailyCeilingReachedError` is an
   `AdvisorUnavailableError`. Tests: a retry asks again, a refusal neither calls nor sleeps, a
   disabled advisor and a failed client never ask.
5. [ ] The three callers pass `vertex_permit(settings)`: `get_or_generate_executive_report`,
   `create_batch_evaluation`, `process_batch_evaluation`. Tests go through the API.
6. [ ] A fallback never replaces a saved AI report. Tests: at the ceiling, during an outage, when
   another request saves one meanwhile, and a saved one that no longer validates.
7. [ ] All gates, mutation checks on the new guards, `CLAUDE.md`, PR to `main`.
