# Data Model: Automated Quality & Cloud Delivery Pipeline, Scalable Runtime & Intelligent Financial Anomaly Detection

**Feature**: `004-automated-cloud-delivery-anomaly-detection`  
**Branch**: `004-automated-cloud-delivery-anomaly-detection`  
**Date**: 2026-11-09  
**Database Engine**: PostgreSQL 16+ (Neon Serverless in production with TLS `ssl=require`, Docker PostgreSQL in local dev & CI)  
**ORM**: SQLAlchemy 2.0 (Async with `AsyncSession`, `Mapped` type annotations, `selectinload`, and PostgreSQL `JSONB`)

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    USER ||--o{ REFRESH_TOKEN : "owns"
    USER ||--o{ AUDIT_JOB : "initiates"
    AUDIT_JOB ||--o{ ANOMALY : "contains (up to 1,000 persisted rows)"
    USER ||--o{ TRANSACTION_BATCH_EVALUATION : "submits"
    TRANSACTION_BATCH_EVALUATION ||--o{ FLAGGED_TRANSACTION_ANOMALY : "identifies (1:N)"

    USER {
        uuid id PK "UUID v4 primary key"
        varchar(255) email UK "Normalized (lowercase, trimmed), unique, indexed"
        varchar(255) hashed_password "Argon2id hash (never exposed in API)"
        boolean is_demo "False for standard users, True for 1-click demo evaluators"
        timestamptz created_at "UTC creation timestamp"
        timestamptz updated_at "UTC last-updated timestamp"
    }

    TRANSACTION_BATCH_EVALUATION {
        uuid id PK "UUID v4 (or deterministic UUID v5 for preloaded demo sample batches)"
        uuid user_id FK "Nullable FK -> users.id (ON DELETE CASCADE), NULL for shared demo sample batches"
        boolean is_sample "True for preloaded read-only recruiter demo sample batches"
        varchar(255) batch_name "Sanitized display label for the transaction batch"
        varchar(32) status "QUEUED, RUNNING, COMPLETED, FAILED"
        varchar(32) evaluation_mode "INTELLIGENT or DETERMINISTIC_FALLBACK"
        boolean is_fallback "True when produced by deterministic fallback engine"
        varchar(128) model_name "Model identifier (e.g., gemini-4-hydrogen or deterministic-fallback-v1)"
        varchar(8) currency "ISO currency code (default USD)"
        integer total_transactions "Total transaction entries in the batch (1..1,000)"
        double_precision total_monetary_volume "Sum of abs(amount) across all transactions in batch (>= 0.0)"
        double_precision total_anomalous_exposure "Sum of abs(amount) across flagged anomalous entries (>= 0.0)"
        double_precision batch_risk_score "Clamped overall batch risk score in [0.0, 100.0]"
        varchar(32) risk_tier "LOW, MODERATE, ELEVATED, CRITICAL"
        integer anomaly_count "Total flagged anomalous transactions in batch (>= 0)"
        text summary_narrative "Concise executive risk assessment narrative for the batch"
        varchar(512) storage_key "Nullable storage key ({batch_id}.batch.json) for queued async payloads"
        text error_message "Nullable user-safe failure reason when status = FAILED"
        timestamptz created_at "UTC creation timestamp"
        timestamptz updated_at "UTC last-updated timestamp"
        timestamptz completed_at "Nullable UTC completion timestamp"
    }

    FLAGGED_TRANSACTION_ANOMALY {
        uuid id PK "UUID v4 primary key"
        uuid batch_evaluation_id FK "References transaction_batch_evaluations.id (ON DELETE CASCADE), indexed"
        varchar(128) transaction_id "Caller-supplied transaction identifier (formula-neutralized)"
        integer row_index "1-based index of the transaction within the submitted batch"
        varchar(64) anomaly_category "AMOUNT_OUTLIER, DUPLICATE_TRANSACTION, ROUND_NUMBER_SPIKE, THRESHOLD_SPLITTING, SUSPICIOUS_DESCRIPTION_OR_INJECTION"
        varchar(16) severity "LOW, MEDIUM, HIGH, CRITICAL"
        double_precision confidence_score "Clamped quantitative confidence score in [0.0, 1.0]"
        double_precision amount "Monetary amount of the flagged transaction"
        varchar(255) counterparty "Formula-neutralized counterparty or merchant name"
        varchar(64) transaction_timestamp "ISO-8601 timestamp or date string of the transaction"
        jsonb audit_flags "Non-empty list of plain-English explanatory audit flags (list[str])"
        text explanation "Concise plain-English explanation of why this transaction was flagged"
        timestamptz created_at "UTC creation timestamp"
    }
```

---

## 2. New Relational Tables (Feature 004)

### 2.1 `TransactionBatchEvaluation` (`transaction_batch_evaluations` table)

Represents a submitted batch of financial transactions and its resulting deterministic + Vertex AI risk assessment (`FR-008`–`FR-011`).

| Column | Type | Nullable | Default | Constraints & Indexes | Description |
|--------|------|----------|---------|-----------------------|-------------|
| `id` | `UUID` | `NO` | `uuid4()` | `PRIMARY KEY` | Globally unique identifier for the batch evaluation (or deterministic UUID v5 for seeded demo samples). |
| `user_id` | `UUID` | `YES` | `NULL` | `FOREIGN KEY (users.id) ON DELETE CASCADE`, `INDEX` | Owning user (`NULL` only when `is_sample = TRUE`). Enforced via `CHECK ((is_sample AND user_id IS NULL) OR (NOT is_sample AND user_id IS NOT NULL))`. |
| `is_sample` | `BOOLEAN` | `NO` | `FALSE` | `INDEX` | `TRUE` for preloaded read-only recruiter demo sample batches; `FALSE` for user-submitted batches. |
| `batch_name` | `VARCHAR(255)` | `NO` | — | `minLength=1`, `maxLength=255` | Sanitized display name of the batch (e.g., `"Q4_2026_Wire_Disbursements_Batch"`). |
| `status` | `VARCHAR(32)` | `NO` | `'COMPLETED'` | `CHECK (status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED'))`, `INDEX` | Lifecycle state of the batch evaluation. |
| `evaluation_mode` | `VARCHAR(32)` | `NO` | `'DETERMINISTIC_FALLBACK'` | `CHECK (evaluation_mode IN ('INTELLIGENT', 'DETERMINISTIC_FALLBACK'))` | Whether the assessment was enriched by Vertex AI (`INTELLIGENT`) or produced by the deterministic baseline fallback (`DETERMINISTIC_FALLBACK`). |
| `is_fallback` | `BOOLEAN` | `NO` | `TRUE` | — | `TRUE` when `evaluation_mode = 'DETERMINISTIC_FALLBACK'`, `FALSE` when `evaluation_mode = 'INTELLIGENT'`. |
| `model_name` | `VARCHAR(128)` | `NO` | `'deterministic-fallback-v1'` | — | Identifier of the model used (e.g., `"gemini-4-hydrogen"` or `"deterministic-fallback-v1"`). |
| `currency` | `VARCHAR(8)` | `NO` | `'USD'` | `minLength=3`, `maxLength=8` | ISO 4217 currency code for the batch (`"USD"`, `"EUR"`, `"GBP"`, `"BRL"`). |
| `total_transactions` | `INTEGER` | `NO` | — | `CHECK (total_transactions >= 1 AND total_transactions <= 1000)` | Exact number of transactions submitted in the batch. |
| `total_monetary_volume` | `FLOAT` (`DOUBLE PRECISION`) | `NO` | `0.0` | `CHECK (total_monetary_volume >= 0.0)` | Deterministic sum of `abs(amount)` across all submitted transactions, rounded to 2 decimal places. |
| `total_anomalous_exposure` | `FLOAT` (`DOUBLE PRECISION`) | `NO` | `0.0` | `CHECK (total_anomalous_exposure >= 0.0)` | Deterministic sum of `abs(amount)` across all flagged anomalous transactions, rounded to 2 decimal places. |
| `batch_risk_score` | `FLOAT` (`DOUBLE PRECISION`) | `NO` | `0.0` | `CHECK (batch_risk_score >= 0.0 AND batch_risk_score <= 100.0)` | Overall batch risk score strictly clamped to `[0.0, 100.0]`. |
| `risk_tier` | `VARCHAR(32)` | `NO` | `'LOW'` | `CHECK (risk_tier IN ('LOW', 'MODERATE', 'ELEVATED', 'CRITICAL'))` | Derived risk tier from `batch_risk_score` (`0.0–19.99`: `LOW`; `20.0–49.99`: `MODERATE`; `50.0–74.99`: `ELEVATED`; `75.0–100.0`: `CRITICAL`). |
| `anomaly_count` | `INTEGER` | `NO` | `0` | `CHECK (anomaly_count >= 0)` | Exact count of `FlaggedTransactionAnomaly` records associated with this batch. |
| `summary_narrative` | `TEXT` | `NO` | `''` | — | Concise plain-English audit summary explaining the batch's risk posture and key findings. |
| `storage_key` | `VARCHAR(512)` | `YES` | `NULL` | — | Optional `StorageProvider` object key (`{batch_id}.batch.json`) storing raw transaction input while `status IN ('QUEUED', 'RUNNING')` for asynchronous Cloud Tasks evaluation. |
| `error_message` | `TEXT` | `YES` | `NULL` | — | User-safe diagnostic failure message when `status = 'FAILED'`. |
| `created_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | Composite index `ix_batch_evaluations_user_created_at (user_id, created_at DESC)` | UTC creation timestamp. |
| `updated_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | — | UTC last-updated timestamp. |
| `completed_at` | `TIMESTAMPTZ` | `YES` | `NULL` | — | UTC timestamp when evaluation finished (`COMPLETED` or `FAILED`). |

---

### 2.2 `FlaggedTransactionAnomaly` (`flagged_transaction_anomalies` table)

Represents an individual anomalous financial transaction entry detected within a `TransactionBatchEvaluation` (`FR-009`, `FR-010`).

| Column | Type | Nullable | Default | Constraints & Indexes | Description |
|--------|------|----------|---------|-----------------------|-------------|
| `id` | `UUID` | `NO` | `uuid4()` | `PRIMARY KEY` | Globally unique identifier for the flagged transaction anomaly. |
| `batch_evaluation_id` | `UUID` | `NO` | — | `FOREIGN KEY (transaction_batch_evaluations.id) ON DELETE CASCADE`, `INDEX` | Reference to the parent `TransactionBatchEvaluation`. |
| `transaction_id` | `VARCHAR(128)` | `NO` | — | `minLength=1`, `maxLength=128` | Formula-neutralized caller transaction identifier (e.g., `"TXN-2026-0042"`). |
| `row_index` | `INTEGER` | `NO` | — | `CHECK (row_index >= 1)` | 1-based position of the transaction in the submitted batch (`1..1,000`). |
| `anomaly_category` | `VARCHAR(64)` | `NO` | — | `CHECK (anomaly_category IN ('AMOUNT_OUTLIER', 'DUPLICATE_TRANSACTION', 'ROUND_NUMBER_SPIKE', 'THRESHOLD_SPLITTING', 'SUSPICIOUS_DESCRIPTION_OR_INJECTION'))` | Primary anomaly classification. |
| `severity` | `VARCHAR(16)` | `NO` | — | `CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL'))` | Standardized severity level. |
| `confidence_score` | `FLOAT` (`DOUBLE PRECISION`) | `NO` | — | `CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0)` | Quantitative confidence score strictly clamped to `[0.0, 1.0]` (rounded to 4 decimal places). |
| `amount` | `FLOAT` (`DOUBLE PRECISION`) | `NO` | — | — | Monetary amount of the transaction. |
| `counterparty` | `VARCHAR(255)` | `NO` | — | — | Formula-neutralized counterparty, vendor, or merchant name. |
| `transaction_timestamp` | `VARCHAR(64)` | `NO` | — | — | Sanitized transaction date/timestamp string (e.g., `"2026-10-15T14:22:00Z"`). |
| `audit_flags` | `JSONB` | `NO` | `[]` | Non-empty `list[str]` (`1..10` items) | Structured list of explanatory audit flags (e.g., `["STATISTICAL_AMOUNT_OUTLIER_ZSCORE", "HIGH_VALUE_WIRE_SPIKE"]`). |
| `explanation` | `TEXT` | `NO` | — | `minLength=10`, `maxLength=1500` | Plain-English explanation detailing why this transaction was flagged and the recommended audit verification step. |
| `created_at` | `TIMESTAMPTZ` | `NO` | `now() UTC` | Composite index `ix_flagged_tx_batch_severity (batch_evaluation_id, severity, row_index)` | UTC creation timestamp. |

---

## 3. Pydantic v2 Request/Response Schemas & Clamping Validators (`backend/app/schemas/batch.py`)

1. **`TransactionItemInput`**:
   - `transaction_id: str` (`min_length=1`, `max_length=128`, trimmed)
   - `timestamp: str` (`min_length=4`, `max_length=64`, trimmed)
   - `amount: float` (finite number; `math.isfinite(amount)` verified)
   - `counterparty: str` (`min_length=1`, `max_length=255`, trimmed)
   - `category: str | None = Field(default=None, max_length=128)`
   - `description: str | None = Field(default=None, max_length=500)`
2. **`TransactionBatchCreateRequest`**:
   - `batch_name: str` (`min_length=1`, `max_length=255`, trimmed)
   - `currency: str = Field(default="USD", min_length=3, max_length=8, pattern=r"^[A-Z]{3,8}$")`
   - `sync: bool = True`
   - `transactions: list[TransactionItemInput] = Field(min_length=1, max_length=1000)`
3. **Clamping Validators (`FR-009`, `FR-010`)**:
   - In internal synthesis/scoring models (`LLMBatchEvaluationSynthesis`, `LLMTransactionEnrichment`) and domain construction helpers:
     - `clamp_batch_risk_score(v: float) -> float`: `round(max(0.0, min(100.0, float(v))), 2)`
     - `clamp_confidence_score(v: float) -> float`: `round(max(0.0, min(1.0, float(v))), 4)`
   - In public OpenAPI response models (`FlaggedTransactionAnomalyResponse`, `TransactionBatchEvaluationResponse`):
     - `batch_risk_score: float = Field(ge=0.0, le=100.0)`
     - `confidence_score: float = Field(ge=0.0, le=1.0)`

---

## 4. State Transitions (`TransactionBatchEvaluation`)

```mermaid
stateDiagram-v2
    [*] --> COMPLETED : POST /api/v1/batches (sync=true -> Deterministic Baseline + Vertex AI / Fallback -> Save DB)
    [*] --> QUEUED : POST /api/v1/batches (sync=false -> Save .batch.json + Enqueue Cloud Task / BackgroundTask)
    QUEUED --> RUNNING : Worker claims batch (POST /api/v1/internal/tasks/batch-evaluations/{batch_id})
    RUNNING --> COMPLETED : Evaluation succeeds -> Persist FlaggedTransactionAnomaly rows -> Delete .batch.json
    RUNNING --> FAILED : Unrecoverable evaluation error -> Record error_message -> Delete .batch.json
```

---

## 5. Alembic Migration Strategy (`0004_create_transaction_batch_evaluations.py`)

1. **Revision Metadata**:
   - `revision = "0004_tx_batch_evaluations"`
   - `down_revision = "0003_exec_report_export"`
2. **Upgrade (`upgrade()`)**:
   - Create table `transaction_batch_evaluations` with all check constraints (`status`, `evaluation_mode`, `risk_tier`, `total_transactions_bounds`, `batch_risk_score_bounds`, `sample_ownership`, non-negative monetary volume/exposure/anomaly count) and indexes (`ix_transaction_batch_evaluations_user_id`, `ix_transaction_batch_evaluations_is_sample`, `ix_transaction_batch_evaluations_status`, `ix_batch_evaluations_user_created_at`).
   - Create table `flagged_transaction_anomalies` with foreign key `batch_evaluation_id -> transaction_batch_evaluations.id (ON DELETE CASCADE)`, check constraints (`anomaly_category`, `severity`, `confidence_score_bounds`, `row_index_positive`), and indexes (`ix_flagged_transaction_anomalies_batch_evaluation_id`, `ix_flagged_tx_batch_severity`).
3. **Downgrade (`downgrade()`)**:
   - Drop table `flagged_transaction_anomalies`, then drop table `transaction_batch_evaluations`.
