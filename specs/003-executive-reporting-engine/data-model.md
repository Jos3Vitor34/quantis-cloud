# Data Model: Vertex AI Executive Financial Reporting, Highlighted Excel Export & Production Cloud Task Integration

**Feature**: `003-executive-reporting-engine`  
**Branch**: `feat/003-executive-reporting-export`  
**Date**: 2026-11-05  
**Database Engine**: PostgreSQL 16+ (Neon Serverless in production, Docker PostgreSQL in local dev)  
**ORM**: SQLAlchemy 2.0 (Async with `AsyncSession`, `Mapped` type annotations, and PostgreSQL `JSONB`)

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    USER ||--o{ REFRESH_TOKEN : "owns"
    USER ||--o{ AUDIT_JOB : "initiates"
    AUDIT_JOB ||--o{ ANOMALY : "contains (up to 1,000 persisted rows)"
    AUDIT_JOB ||--o| EXECUTIVE_REPORT_JSONB : "caches 1:1 in executive_report column"
    AUDIT_JOB ||--o| EXPORT_WORKBOOK_ARTIFACT : "tracks via export_storage_key"

    USER {
        uuid id PK "UUID v4 primary key"
        varchar(255) email UK "Normalized (lowercase, trimmed), unique, indexed"
        varchar(255) hashed_password "Argon2id hash (never exposed in API)"
        boolean is_demo "False for standard users, True for 1-click demo evaluators"
        timestamptz created_at "UTC creation timestamp"
        timestamptz updated_at "UTC last-updated timestamp"
    }

    AUDIT_JOB {
        uuid id PK "UUID v4 (or deterministic UUID v5 for preloaded demo samples)"
        uuid user_id FK "Nullable FK -> users.id (ON DELETE CASCADE), NULL for shared demo samples"
        boolean is_sample "True for preloaded read-only recruiter demo sample jobs"
        varchar(255) filename "Sanitized original filename (e.g., Q3_Ledger.xlsx)"
        varchar(16) file_format "CSV or XLSX"
        bigint file_size_bytes "Uploaded file size in bytes"
        varchar(32) status "PENDING, PROCESSING, COMPLETED, FAILED"
        jsonb key_columns "Nullable list of caller-supplied key column names (list[str])"
        integer row_count "Nullable total data rows extracted"
        integer column_count "Nullable total columns extracted"
        integer anomaly_count "Total anomalies detected across dataset"
        jsonb metadata_summary "Structured column profiles, Benford stats, and aggregate counts"
        jsonb executive_report "Nullable cached ExecutiveReportResponse JSONB payload (Feature 003)"
        timestamptz executive_report_generated_at "Nullable UTC timestamp of last executive report synthesis (Feature 003)"
        varchar(512) export_storage_key "Nullable storage key ({job_id}.export.xlsx) for cached Excel export (Feature 003)"
        text error_message "Nullable user-safe failure reason when status = FAILED"
        timestamptz created_at "UTC job creation timestamp"
        timestamptz updated_at "UTC last-updated timestamp"
        timestamptz completed_at "Nullable UTC completion/failure timestamp"
    }

    ANOMALY {
        uuid id PK "UUID v4 primary key"
        uuid audit_job_id FK "References audit_jobs.id (ON DELETE CASCADE), indexed"
        varchar(32) anomaly_type "BENFORD_VIOLATION, OUTLIER_IQR, OUTLIER_MODIFIED_ZSCORE, DUPLICATE_EXACT, DUPLICATE_PARTIAL, FORMULA_INJECTION, MISSING_VALUE"
        varchar(16) severity "LOW, MEDIUM, HIGH, CRITICAL"
        integer row_index "Nullable 1-based physical sheet row number (NULL for column-level or header findings; legacy DATA_ROW jobs store 1-based data row)"
        varchar(255) column_name "Nullable sanitized column name"
        text observed_value "Neutralized string representation of the observed value"
        text expected_or_threshold "Expected reference, fence bound, threshold, or first-seen row"
        jsonb details "Structured mathematical context"
        timestamptz created_at "UTC creation timestamp"
    }
```

---

## 2. Extended & New Domain Structures

### 2.1 `AuditJob` (`audit_jobs` table — Feature 003 Extensions)

Feature 003 extends `audit_jobs` via Alembic migration `0003_add_executive_report_and_export_fields.py` with three nullable columns to support idempotent executive report caching (`FR-002`) and cached `.xlsx` export artifact tracking (`FR-003`, `FR-005`) without introducing extra relational joins on status/list polling queries:

| Column | Type | Nullable | Default | Constraints & Loading Strategy | Description |
|--------|------|----------|---------|--------------------------------|-------------|
| `executive_report` | `JSONB` | `YES` | `NULL` | Deferred on `/audits` list, `/audits/{job_id}` status, and `/audits/{job_id}/report` queries (`defer(AuditJob.executive_report)`) | Cached `ExecutiveReportResponse` payload synthesized by Vertex AI (or deterministic fallback) and reconciled 1:1 against `metadata_summary`. |
| `executive_report_generated_at` | `TIMESTAMPTZ` | `YES` | `NULL` | Populated whenever `executive_report` is written | UTC timestamp when `executive_report` was last generated or force-regenerated. |
| `export_storage_key` | `VARCHAR(512)` | `YES` | `NULL` | Pattern: `^[0-9a-f-]{36}\.export\.xlsx$` | Storage provider object key (`{job_id}.export.xlsx`) for the cached multi-sheet highlighted Excel workbook. |

#### Query Deferral Invariant (`fastapi-async-review`)
- `_NOT_IN_JOB_RESPONSE` in `backend/app/services/audit_service.py` MUST include `defer(AuditJob.executive_report)` alongside `defer(AuditJob.metadata_summary)` and `defer(AuditJob.key_columns)` so lightweight status polling (`GET /api/v1/audits/{job_id}`, `< 10ms` p95) and job listing (`GET /api/v1/audits`) never transfer large JSONB blobs over the database wire.

---

### 2.2 `ExecutiveReport` (`ExecutiveReportResponse` Pydantic v2 & JSONB Schema)

Represents the structured executive financial narrative and reconciled risk metrics for a `COMPLETED` `AuditJob`.

| Field | Type | Nullable | Constraints | Description |
|-------|------|----------|-------------|-------------|
| `job_id` | `UUID` | `NO` | Must equal `AuditJob.id` | Identifier of the parent `AuditJob`. |
| `executive_summary` | `str` | `NO` | `minLength=20`, `maxLength=4000` | Board-level narrative synthesizing findings across the 7 anomaly classes. |
| `total_calculated_financial_exposure` | `float` | `NO` | `>= 0.0` (rounded to 2 decimal places) | Deterministic monetary exposure summed across deduplicated `OUTLIER_IQR` and `OUTLIER_MODIFIED_ZSCORE` rows targeting `exposure_column` (`0.0` when no monetary column or zero outlier anomalies on `exposure_column`). |
| `exposure_currency` | `str` | `NO` | `minLength=3`, `maxLength=8`, default `"USD"` | ISO currency code inferred from `exposure_column` header tokens (e.g., `"USD"`, `"EUR"`, `"GBP"`, `"BRL"`). |
| `exposure_column` | `str \| None` | `YES` | `maxLength=255` | Sanitized name of the first qualifying numeric monetary column in left-to-right header order (`None` only if no monetary column exists in `metadata_summary.columns`; populated even when `total_anomalies == 0`). |
| `total_anomalies` | `int` | `NO` | `>= 0`, `== metadata_summary.total_detected_anomalies` | Exact total anomaly count across the dataset, deterministically reconciled against `metadata_summary`. |
| `severity_breakdown` | `ExecutiveSeverityBreakdown` | `NO` | Exact match with `metadata_summary.anomaly_counts_by_severity` | Explicit integer counts for `CRITICAL`, `HIGH`, `MEDIUM`, and `LOW` anomalies. |
| `key_patterns` | `list[ExecutiveKeyPattern]` | `NO` | `0..10` items | Synthesized cross-column and behavioral patterns mapped to the 7 `AnomalyType` classes. |
| `priority_remediation_actions` | `list[ExecutiveRemediationAction]` | `NO` | `1..10` items | Ordered internal control and accounting remediation actions (`priority`: `"IMMEDIATE"`, `"SHORT_TERM"`, `"MEDIUM_TERM"`). |
| `model_name` | `str` | `NO` | `minLength=1`, `maxLength=128` | Identifier of the model that produced the synthesis (e.g., `"gemini-4-hydrogen"` or `"deterministic-fallback-v1"`). |
| `is_fallback` | `bool` | `NO` | `True` when generated by the deterministic fallback engine | Indicates whether the narrative was produced by the deterministic fallback synthesizer due to disabled/unavailable Vertex AI. |
| `generated_at` | `datetime` | `NO` | UTC `TIMESTAMPTZ` (`ISO-8601`) | UTC timestamp when this executive report was generated. |

#### Nested Sub-Schemas (`ExecutiveReportResponse`)

1. **`ExecutiveSeverityBreakdown`**:
   - `CRITICAL: int` (`>= 0`)
   - `HIGH: int` (`>= 0`)
   - `MEDIUM: int` (`>= 0`)
   - `LOW: int` (`>= 0`)
2. **`ExecutiveKeyPattern`**:
   - `anomaly_type: AnomalyType` (`BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`)
   - `severity: AnomalySeverity` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`)
   - `affected_columns: list[str]`
   - `anomaly_count: int` (`>= 1`, reconciled against `metadata_summary.anomaly_counts_by_type[anomaly_type]`)
   - `headline: str` (`minLength=5`, `maxLength=255`)
   - `narrative: str` (`minLength=10`, `maxLength=1500`)
   - `financial_risk_impact: str` (`minLength=5`, `maxLength=500`)
3. **`ExecutiveRemediationAction`**:
   - `priority: Literal["IMMEDIATE", "SHORT_TERM", "MEDIUM_TERM"]`
   - `control_area: str` (`minLength=3`, `maxLength=120`, e.g., `"Accounts Payable Approval Controls"`, `"Spreadsheet Formula Sanitization"`, `"Vendor Master Duplicate Prevention"`)
   - `action: str` (`minLength=10`, `maxLength=1000`)

---

### 2.3 `AuditExportArtifact` (Multi-Sheet `.xlsx` Workbook Structure)

Generated by `backend/app/services/excel_exporter.py` and cached in `StorageProvider` under `{job_id}.export.xlsx`:

| Worksheet Index & Title | Purpose | Key Contents & Styling Rules |
|-------------------------|---------|------------------------------|
| **1. `Executive KPI Dashboard`** | High-level executive & audit workpaper cover sheet | Banner header (`#0F172A`), job metadata block, `Severity Breakdown` table (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`), `Anomalies by Class` table (all 7 classes), `Benford's Law Analysis` table ($\chi^2$, $p$-value, status per numeric column), and `Executive Summary & Remediation` block. |
| **2. `Highlighted Audited Data`** | Full dataset grid with visual cell/row highlighting & audit comments | Row 1: Sanitized headers (`#1E293B` fill, bold white font; `BENFORD_VIOLATION` header cells receive severity border + `Comment`). Rows `2..N+1`: Retained non-blank dataset rows (matched by source physical row number for `row_index_basis = 'PHYSICAL'` jobs, or by 1-based data-row position for legacy `'DATA_ROW'` jobs) with **100% formula neutralization** (`'` prefix and `data_type = "s"` on `FORMULA_INJECTION` cells), conditional severity fill/border (`CRITICAL` `#FEE2E2` > `HIGH` `#FFEDD5` > `MEDIUM` `#FEF9C3` > `LOW` `#E0F2FE`), and aggregated OpenPyXL `Comment` notes. |
| **3. `Anomaly Findings Log`** | Filterable tabular register of persisted anomalies (up to 1,000 rows) | Columns: `Rank`, `Severity`, `Anomaly Type`, `Row Index`, `Column Name`, `Observed Value` (formula-neutralized), `Expected / Threshold`. Includes frozen header row (`A2`) and Excel auto-filter. |

---

## 3. State & Lifecycle Transitions (Executive Report & Export)

```mermaid
stateDiagram-v2
    state "AuditJob COMPLETED" as Completed
    state "Cached ExecutiveReport (PostgreSQL JSONB)" as ReportCached
    state "Cached Export Workbook (StorageProvider .export.xlsx)" as ExportCached

    Completed --> ReportCached : GET /executive-report?force=false (Cache Miss -> Vertex AI / Fallback -> Save JSONB)
    ReportCached --> ReportCached : GET /executive-report?force=false (Cache Hit -> Immediate 200 OK)
    ReportCached --> ReportCached : GET /executive-report?force=true (Rate Limit Check -> Regenerate -> Overwrite JSONB)

    Completed --> ExportCached : GET /export (Cache Miss -> OpenPyXL 3-Sheet Build -> Save .export.xlsx)
    ExportCached --> ExportCached : GET /export (ENV=local -> 200 OK Binary Stream | ENV=production -> 307 GCS Signed URL v4)
```

---

## 4. Alembic Migration Strategy (`0003_add_executive_report_and_export_fields.py`)

1. **Revision Metadata**:
   - `revision = "0003_exec_report_export"`
   - `down_revision = "0002_audit_jobs_anomalies"`
2. **Upgrade (`upgrade()`)**:
   - `op.add_column("audit_jobs", sa.Column("executive_report", postgresql.JSONB(astext_type=sa.Text()), nullable=True))`
   - `op.add_column("audit_jobs", sa.Column("executive_report_generated_at", sa.DateTime(timezone=True), nullable=True))`
   - `op.add_column("audit_jobs", sa.Column("export_storage_key", sa.String(length=512), nullable=True))`
3. **Downgrade (`downgrade()`)**:
   - Drop columns `export_storage_key`, `executive_report_generated_at`, and `executive_report` from `audit_jobs`.
