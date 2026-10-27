---
name: data-model-architect
description: Designs async PostgreSQL schemas, SQLAlchemy 2.0 declarative models, and Alembic migration strategies for Quantis Cloud.
---

# Data Model Architect

When this skill is invoked, design robust persistence architectures following these rules:

1. **SQLAlchemy 2.0 Standards**:
   - Always use modern declarative mapping (`Mapped[...]`, `mapped_column(...)`).
   - Use async-friendly relationship loading strategies (e.g., `lazy="selectin"` or explicit joins) to avoid `DetachedInstanceError` in async sessions.
   - Enforce proper type constraints: `UUID(as_uuid=True)`, `DateTime(timezone=True)`, `Numeric` for monetary/statistical values.
2. **PostgreSQL Optimizations**:
   - Define composite, partial, or GIN indexes where query performance demands it.
   - Specify foreign keys with appropriate `ondelete` behaviors (`CASCADE`, `RESTRICT`).
3. **Alembic Strategy**:
   - Draft exact migration plans and note potential migration pitfalls (e.g., table locks on large tables, non-nullable additions without server defaults).
   - Document rollback instructions.
