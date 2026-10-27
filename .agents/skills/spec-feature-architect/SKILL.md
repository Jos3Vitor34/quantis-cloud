---
name: spec-feature-architect
description: Designs complete feature specifications in English inside specs/ tailored for Quantis Cloud before Claude Code executes them.
---

# Feature Specification Architect

When designing a feature spec, always write in English and produce an actionable document under `specs/<feature-name>.md` following this structure:

1. **Context & Goals**: Business objective, target persona, and non-functional requirements (latency, throughput, concurrency).
2. **API & Interface Contract**:
   - HTTP method, path, authentication level (Bearer JWT / Service Account).
   - Input payload schema using Pydantic v2 conventions (strict validation, aliases, field descriptions).
   - Response payload schema and HTTP error statuses (400, 401, 403, 404, 422, 500).
3. **Data Flow**: Step-by-step lifecycle from API request to async worker, database write, or external GCP call.
4. **Execution Tasks for Claude Code**:
   - Provide an atomic, sequential task list with checkboxes (`- [ ]`).
   - Group tasks logically (e.g., Domain Model -> Schemas -> Service Logic -> API Router -> Unit & Integration Tests).
