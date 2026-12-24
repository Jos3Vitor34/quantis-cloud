# Data Model: Spreadsheet Ingestion & Statistical Auditing Engine

**Feature**: `002-spreadsheet-audit-engine`  
**Date**: 2026-10-30  
**Database Engine**: PostgreSQL 16+ (Neon Serverless in production, Docker PostgreSQL in local dev)  
**ORM**: SQLAlchemy 2.0 (Async with `AsyncSession`, `Mapped` type annotations, and PostgreSQL `JSONB`)

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    USER ||--o{ REFRESH_TOKEN : "owns"
    USER ||--o{ AUDIT_JOB : "initiates"
    AUDIT_JOB ||--o{ ANOMALY : "contains (up to 1,000 persisted rows)"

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
        varchar(255) column_name "Nullable sanitized column name (NULL for full-row exact duplicates)"
        text observed_value "Neutralized string representation of the observed value or digit distribution"
        text expected_or_threshold "Expected reference, fence bound, threshold, or first-seen row"
        jsonb details "Structured mathematical context (z_score, chi_square, p_value, duplicate_rows)"
        timestamptz created_at "UTC creation timestamp"
    }
```

---

## 2. Entities & Field Specifications

### 2.1 `AuditJob` (`audit_jobs` table)

Represents an asynchronous spreadsheet ingestion and statistical auditing job owned by a `User` (or a preloaded read-only sample job visible to `is_demo = true` sessions).

| Column | Type | Nullable | Default | Constraints & Indexes | Description |
|--------|------|----------|---------|-----------------------|-------------|
| `id` | `UUID` | `NO` | `uuid4()` | Primary Key (`pk_audit_jobs`) | Globally unique identifier for the audit job. |
| `user_id` | `UUID` | `YES` | `NULL` | Foreign Key (`users.id`, `ON DELETE CASCADE`), `INDEX` (`ix_audit_jobs_user_id`) | Owning user (`NULL` only when `is_sample = true`). |
| `is_sample` | `BOOLEAN` | `NO` | `false` | `INDEX` (`ix_audit_jobs_is_sample`) | `true` for preloaded read-only demo sample jobs; `false` for user-uploaded jobs. |
| `filename` | `VARCHAR(255)` | `NO` | — | — | Sanitized display filename (`basename`, max 255 chars). |
| `file_format` | `VARCHAR(16)` | `NO` | — | Enum: `CSV`, `XLSX` | Validated spreadsheet container format. |
| `file_size_bytes` | `BIGINT` | `NO` | — | `> 0` (`<= 26,214,400` standard, `<= 5,242,880` demo) | Size of the uploaded spreadsheet in bytes. |
| `status` | `VARCHAR(32)` | `NO` | `'PENDING'` | Enum: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, `INDEX` (`ix_audit_jobs_status`) | Current lifecycle state of the audit job. |
| `key_columns` | `JSONB` | `YES` | `NULL` | PostgreSQL `JSONB` (`list[str] \| None`) | Optional caller-supplied list of trimmed column names from `POST /api/v1/audits`; persisted on the job so background queue messages remain lean and pass only `job_id`. |
| `row_count` | `INTEGER` | `YES` | `NULL` | `>= 0` | Total data rows parsed (populated upon `COMPLETED`). |
| `column_count` | `INTEGER` | `YES` | `NULL` | `>= 0` | Total columns parsed (populated upon `COMPLETED`). |
| `anomaly_count` | `INTEGER` | `NO` | `0` | `>= 0` | Total number of anomalies detected across the dataset. |
| `row_index_basis` | `VARCHAR(16)` | `NO` | `'DATA_ROW'` | `CHECK (row_index_basis IN ('DATA_ROW', 'PHYSICAL'))` (expand-only migration `0007`) | Internal persistence metadata (not exposed in `AuditJobResponse`) distinguishing legacy 1-based data-row jobs (`'DATA_ROW'`) from 1-based physical row jobs (`'PHYSICAL'`, set by worker completion and `demo_seed.py`). |
| `metadata_summary` | `JSONB` | `YES` | `NULL` | PostgreSQL `JSONB` | Structured dataset metadata, column profiles, Benford's Law distributions, key columns used, and aggregate anomaly counts by type/severity. |
| `error_message` | `TEXT` | `YES` | `NULL` | — | User-safe diagnostic message populated only when `status = 'FAILED'`. |
| `created_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | — | UTC creation timestamp. |
| `updated_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | Auto-updated on modification | UTC last-updated timestamp. |
| `completed_at` | `TIMESTAMPTZ` | `YES` | `NULL` | — | UTC timestamp when the job reached `COMPLETED` or `FAILED`. |

#### Composite Indexes (`audit_jobs`)
- `ix_audit_jobs_user_created_at`: `(user_id, created_at DESC)` for fast tenant-scoped job listing (`GET /api/v1/audits`).

#### Domain Invariants (`AuditJob`)
1. **Tenant Ownership & Demo Sample Isolation**:
   - Every user-uploaded job MUST have `user_id = current_user.id` and `is_sample = false`.
   - Preloaded sample jobs MUST have `is_sample = true` and `user_id IS NULL`.
   - Standard users (`current_user.is_demo == false`) MAY ONLY access jobs where `audit_job.user_id == current_user.id`.
   - Demo users (`current_user.is_demo == true`) MAY access jobs where `audit_job.user_id == current_user.id OR audit_job.is_sample == true`.
   - When an expired demo user is purged by maintenance cleanup, `ON DELETE CASCADE` on `audit_jobs.user_id` automatically deletes that demo user's uploaded `AuditJob` and child `Anomaly` rows while leaving shared `is_sample = true` jobs untouched.
2. **Tiered Upload Size, Row & Column Guardrails**:
   - Standard user (`is_demo = false`): `file_size_bytes <= 26,214,400` (25 MB), `row_count <= 100,000`, and `column_count <= 100` (`MAX_COLUMNS_STANDARD = 100`).
   - Demo user (`is_demo = true`): `file_size_bytes <= 5,242,880` (5 MB), `row_count <= 25,000`, and `column_count <= 50` (`MAX_COLUMNS_DEMO = 50`).

---

### 2.2 `Anomaly` (`anomalies` table)

Represents an individual deterministic statistical or structural finding linked to an `AuditJob`.

| Column | Type | Nullable | Default | Constraints & Indexes | Description |
|--------|------|----------|---------|-----------------------|-------------|
| `id` | `UUID` | `NO` | `uuid4()` | Primary Key (`pk_anomalies`) | Globally unique identifier for the anomaly record. |
| `audit_job_id` | `UUID` | `NO` | — | Foreign Key (`audit_jobs.id`, `ON DELETE CASCADE`), `INDEX` (`ix_anomalies_audit_job_id`) | Reference to the parent `AuditJob`. |
| `anomaly_type` | `VARCHAR(32)` | `NO` | — | Enum: `BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE` | Category of the detected anomaly. |
| `severity` | `VARCHAR(16)` | `NO` | — | Enum: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` | Severity classification of the finding. |
| `row_index` | `INTEGER` | `YES` | `NULL` | `>= 1` when present | 1-based physical row number in the spreadsheet counting header and blank rows (CSV: 1 record per row even with quoted line breaks; `NULL` for column-wide or header findings; legacy `DATA_ROW` jobs retain 1-based data rows). |
| `column_name` | `VARCHAR(255)` | `YES` | `NULL` | — | Sanitized column name (`NULL` for full-row `DUPLICATE_EXACT` findings). |
| `observed_value` | `TEXT` | `NO` | — | Formula-neutralized | Neutralized string representation of the anomalous cell value, duplicate key tuple, or observed summary. |
| `expected_or_threshold` | `TEXT` | `NO` | — | — | Human-readable threshold, fence bound, critical value, or first-seen row reference. |
| `details` | `JSONB` | `YES` | `NULL` | PostgreSQL `JSONB` | Structured context payload (e.g., `chi_square`, `p_value`, `modified_z_score`, `iqr_lower`, `iqr_upper`, `duplicate_row_indices`). |
| `created_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | — | UTC creation timestamp. |

#### Composite Indexes (`anomalies`)
- `ix_anomalies_job_type_severity`: `(audit_job_id, anomaly_type, severity)` for fast filtered report queries on `GET /api/v1/audits/{job_id}/report`.

#### Domain Invariants (`Anomaly`)
1. **Capped Relational Persistence (`1,000` rows/job)**: At most `1,000` `Anomaly` rows are inserted per `AuditJob`, ordered deterministically by severity (`CRITICAL` > `HIGH` > `MEDIUM` > `LOW`), `row_index ASC NULLS FIRST`, `column_name ASC NULLS FIRST`, and `anomaly_type ASC`. Exact total counts (even when $> 1,000$) are always recorded in `AuditJob.metadata_summary`.
2. **Formula Neutralization at Rest**: `observed_value` MUST never begin with an unescaped executable `=`, `+`, `-`, or `@` formula trigger; any detected formula trigger is prefixed with `'` prior to persistence. Isolated `-` or `+` cells, `-`/`+` followed strictly by whitespace (GAAP/IFRS zero-balance placeholders), and valid signed numeric/currency literals are exempt.

---

## 3. State Transitions (`AuditJob` Lifecycle)

```mermaid
stateDiagram-v2
    [*] --> PENDING : POST /api/v1/audits (Passes size & magic-byte validation)
    PENDING --> PROCESSING : Background task starts parsing & statistical engine
    PROCESSING --> COMPLETED : Metadata, Benford, IQR, Modified Z-Score & Duplicates persisted
    PROCESSING --> FAILED : Unreadable sheet, empty table, or row limit exceeded
    COMPLETED --> [*]
    FAILED --> [*]
```

- Note: `PROCESSING --> FAILED` covers unreadable sheets, empty tables, row limits exceeded (`MAX_ROWS_STANDARD`/`MAX_ROWS_DEMO`), or column limits exceeded (`MAX_COLUMNS_STANDARD`/`MAX_COLUMNS_DEMO`).

---

## 4. `metadata_summary` JSONB Structure & Pydantic v2 Schemas

When `AuditJob.status == "COMPLETED"`, `metadata_summary` conforms to `AuditMetadataSummary`:

| Schema | Key Fields | Validation & Description |
|--------|------------|--------------------------|
| `ColumnProfile` | `name`, `raw_name`, `inferred_type`, `non_null_count`, `missing_count`, `missing_ratio`, `unique_count`, `mean`, `median`, `std_dev`, `min_value`, `max_value`, `iqr`, `mad` | `inferred_type` in `("NUMERIC", "CATEGORICAL", "DATETIME", "BOOLEAN", "EMPTY")`. Numeric statistics are `float \| None`. |
| `BenfordDigitStat` | `digit` (`1..9`), `observed_count`, `observed_ratio`, `expected_ratio`, `expected_count` | First-digit breakdown for Benford's Law charts and tables. |
| `BenfordColumnAnalysis` | `column_name`, `eligible`, `sample_size`, `chi_square`, `p_value`, `critical_value`, `conforms`, `status`, `digit_distribution` | `status` in `("CONFORMS", "VIOLATION", "INSUFFICIENT_SAMPLE_SIZE")`; `critical_value = 15.507313` ($\alpha = 0.05, df = 8$). |
| `AuditMetadataSummary` | `sheet_name`, `sanitized_headers`, `key_columns_used`, `total_detected_anomalies`, `persisted_anomaly_count`, `anomaly_counts_by_type`, `anomaly_counts_by_severity`, `columns`, `benford_analyses` | Top-level deterministic summary stored in `audit_jobs.metadata_summary` and returned in `AuditReportResponse`. |

---

## 5. Alembic Migration Strategy (`0002_create_audit_jobs_and_anomalies.py`)

1. **Upgrade (`upgrade()`)**:
   - Create table `audit_jobs` with `id`, `user_id` (`FK -> users.id ON DELETE CASCADE`), `is_sample`, `filename`, `file_format`, `file_size_bytes`, `status`, `key_columns` (`postgresql.JSONB`), `row_count`, `column_count`, `anomaly_count`, `metadata_summary` (`postgresql.JSONB`), `error_message`, `created_at`, `updated_at`, `completed_at`.
   - Create indexes `ix_audit_jobs_user_id`, `ix_audit_jobs_is_sample`, `ix_audit_jobs_status`, and `ix_audit_jobs_user_created_at`.
   - Create table `anomalies` with `id`, `audit_job_id` (`FK -> audit_jobs.id ON DELETE CASCADE`), `anomaly_type`, `severity`, `row_index`, `column_name`, `observed_value`, `expected_or_threshold`, `details` (`postgresql.JSONB`), `created_at`.
   - Create indexes `ix_anomalies_audit_job_id` and `ix_anomalies_job_type_severity`.
2. **Downgrade (`downgrade()`)**:
   - Drop `anomalies` indexes and table, then drop `audit_jobs` indexes and table in reverse dependency order.
