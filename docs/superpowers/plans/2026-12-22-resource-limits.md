# Resource limits and input hardening — plan

Design: `docs/superpowers/specs/2026-12-22-resource-limits-design.md`.
Branch: `fix/resource-limits-and-input-hardening`. Each step is Red, then Green.

1. [ ] `core/body_guard.py`: per-route body limits, sign-in check and slots for large bodies.
2. [ ] `services/workbook_guard.py`: bounded workbook reads; `_load_xlsx` uses them.
3. [ ] NUL characters refused at the schema; report `offset` past the end.
4. [ ] Locked dependency updates (`uv.lock`, `package-lock.json`).
5. [ ] nginx gzip.
6. [ ] Measurements on the 1 GiB container, all gates, `CLAUDE.md`, PR to `main`.
