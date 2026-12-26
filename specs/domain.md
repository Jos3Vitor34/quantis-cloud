# Quantis Cloud — Canonical Domain Specification (`specs/domain.md`)

**Status**: Active | **Single Source of Truth**: Domain Entities & Business Invariants  
**Last Updated**: 2026-12-26 (Storage failure semantics—`503 STORAGE_UNAVAILABLE` on upload/queued-batch/unreadable-export, binary streaming fallback when export signing fails, and resilient maintenance sweep deletion—amended in §2.3, §2.6, §2.8, and §2.9)

---

## 1. Domain Overview

Quantis Cloud is a serverless SaaS platform on Google Cloud Platform (GCP) for deterministic statistical spreadsheet auditing and AI-assisted financial reporting. This document defines the canonical domain entities, invariants, and business logic rules that govern all backend models (`SQLAlchemy 2.0`), API schemas (`Pydantic v2`), and frontend TypeScript interfaces.

---

## 2. Core Entities

### 2.1 `User` (`users`)

Represents an authenticated actor in Quantis Cloud—either a persistent registered financial analyst (`is_demo = false`) or a temporary 1-Click Recruiter Demo evaluator (`is_demo = true`).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Globally unique identifier for the user. |
| `email` | `EmailAddress` | `VARCHAR(255)` (`UNIQUE`, `INDEX`) | Yes | — | Normalized (trimmed, lowercased) email address. Demo sessions generate `demo-<uuid>@demo.quantis.local`. |
| `hashed_password` | `Argon2idHash` | `VARCHAR(255)` | Yes | — | Non-reversible Argon2id password hash (`$argon2id$...`). Never exposed in API responses or logs. |
| `is_demo` | `Boolean` | `BOOLEAN` (`INDEX`) | Yes | `false` | `true` for temporary 1-Click Recruiter Demo accounts; `false` for registered standard accounts. |
| `token_version` | `Integer` | `INTEGER` (`NOT NULL`, `server_default=0`) | Yes | `0` | Monotonic session generation counter (`>= 0`, Feature 008). Embedded in access JWTs as `ver`; incremented atomically on `POST /auth/change-password` and `POST /auth/logout-all` to immediately invalidate all active access JWTs without extra DB queries. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Account creation timestamp in UTC. |
| `updated_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Last modification timestamp in UTC. |

#### `User` Business Invariants
1. **Email Normalization**: All email addresses MUST be stripped of leading/trailing whitespace and converted to lowercase prior to validation, uniqueness checks, persistence, or lookup.
2. **Password Hashing & Confidentiality**: Plaintext passwords MUST be between 8 and 128 characters (containing at least one letter and one digit) and hashed exclusively with Argon2id (`pwdlib[argon2]`). `hashed_password` MUST NEVER leave the persistence/service boundary.
3. **Recruiter Demo Session TTL & Isolation**:
   - Demo users (`is_demo = true`) have a hard session Time-To-Live (TTL) of **1 hour** from `user.created_at`.
   - Once `now_utc >= user.created_at + 1 hour`, all access token validations and session refresh attempts for that demo user MUST be denied (`401 Unauthorized`).
   - Demo users MUST NOT authenticate via standard email/password login (`POST /api/v1/auth/login`).
   - Demo users unlock read-only preloaded sample `AuditJob` and `Anomaly` datasets via the `is_demo = true` attribute/JWT claim without duplicating sample database rows per login.
4. **Standard Account Persistence & Retention Disclosure (added 2026-12-22)**:
   - Registered standard `User` accounts (`is_demo = false`) MUST NEVER be automatically deleted by the maintenance sweep; only their terminal `AuditJob` and `TransactionBatchEvaluation` records are pruned under the retention bounds in §2.9.
   - The registration screen MUST clearly inform visitors of the standard-account data retention window and caps (`30` days, up to `25` audits and `25` transaction batches per account, with oldest records pruned first if platform storage capacity is reached) in both English and Portuguese (`frontend/src/i18n/en.ts`, `frontend/src/i18n/ptBR.ts`).
5. **Password Change & Immediate Global Session Revocation (`Feature 008`)**:
   - Standard users (`is_demo = false`) MAY rotate their password via `POST /api/v1/auth/change-password` by presenting their valid `current_password` and a compliant `new_password` (8–128 chars, >= 1 letter and >= 1 digit, distinct from `current_password`). Demo users (`is_demo = true`) MUST be rejected with `403 Forbidden` (`AUTH_DEMO_FORBIDDEN`). Wrong `current_password` MUST return `403 Forbidden` (`AUTH_INVALID_CREDENTIALS`) so authenticated clients do not confuse a wrong current password with an expired Bearer JWT (`401`).
   - On password change, the API MUST atomically lock the `User` row (`SELECT ... FOR UPDATE`), update `hashed_password`, increment `token_version += 1`, revoke all active `RefreshToken` rows for `user.id`, reset the account's failed-login rate-limit bucket, and issue a fresh `TokenResponse` (with the new `ver = token_version`, new `family_id`, and fresh `session_expires_at`).
   - Any authenticated user MAY terminate every active session across all devices via `POST /api/v1/auth/logout-all` (not rate-limited), which atomically locks the `User` row, increments `token_version += 1`, and revokes all active `RefreshToken` rows for `user.id`.
   - Every access JWT MUST embed `ver = user.token_version` (omitted `ver` in legacy pre-008 tokens defaults to `0` for zero-downtime rolling deploy compatibility). `get_current_user` MUST reject any access JWT whose `ver != user.token_version` with `401 Unauthorized` (`AUTH_TOKEN_REVOKED`).

---

### 2.2 `RefreshToken` (`refresh_tokens`)

Represents a revocable long-lived session credential linked to a `User` to support single-use token rotation and explicit logout.

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Unique identifier for the refresh session record. |
| `user_id` | `UUID` | `UUID` (FK -> `users.id`, `ON DELETE CASCADE`, `INDEX`) | Yes | — | Reference to the owning `User`. |
| `token_hash` | `SHA256Hex` | `VARCHAR(64)` (`UNIQUE`, `INDEX`) | Yes | — | Hex-encoded SHA-256 digest of the opaque refresh token (`secrets.token_urlsafe(48)`). |
| `family_id` | `UUID?` | `UUID` (Nullable, `INDEX`) | No | `NULL` (legacy rows); `uuid4()` on new logins | Shared identifier linking every refresh token rotated from a single login chain (Feature 008). Replaying a revoked token revokes all active tokens sharing its `family_id`. |
| `session_expires_at` | `TimestampUTC?` | `TIMESTAMPTZ` (Nullable) | No | `NULL` (legacy rows); `created_at + 30 days` (standard) / `user.created_at + 1h` (demo) | Immutable absolute session lifetime ceiling carried across rotations (Feature 008). Legacy rows with `NULL` default to `created_at + MAX_SESSION_LIFETIME_DAYS`. |
| `expires_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | — | UTC expiration (`min(created_at + 7 days, session_expires_at)` for standard users; `user.created_at + 1 hour` for demo users). |
| `revoked_at` | `TimestampUTC?` | `TIMESTAMPTZ` (Nullable) | No | `NULL` | UTC timestamp set when rotated via `/auth/refresh` or revoked via `/auth/logout`. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Creation timestamp in UTC. |

#### `RefreshToken` Business Invariants
1. **Hash-Only Storage**: Raw refresh tokens MUST NEVER be stored in persistent storage; only `SHA-256(raw_token)` is persisted in `token_hash`.
2. **Single-Use Rotation & Absolute Session Lifetime (`Feature 008`)**:
   - Presenting a valid `refresh_token` to `POST /api/v1/auth/refresh` MUST atomically mark `revoked_at = now_utc` on the used token record and issue a brand-new `RefreshToken` record inheriting the exact same `family_id` (or assigning one for legacy rows) and the immutable `session_expires_at` ceiling (`MAX_SESSION_LIFETIME_DAYS`, default `30` days, `>= REFRESH_TOKEN_EXPIRE_DAYS`).
   - Standard sessions MUST NOT renew past `session_expires_at`: once `now_utc >= effective_session_expires_at`, `/auth/refresh` MUST reject with `401 Unauthorized` (`AUTH_TOKEN_EXPIRED`). Issued `expires_at` and access JWT `expires_in` MUST be clamped to `session_expires_at - now_utc`.
3. **Replay Detection & Family Revocation (`Feature 008`)**:
   - Any `RefreshToken` where `revoked_at IS NOT NULL`, `now_utc >= expires_at`, `now_utc >= effective_session_expires_at`, or (for `user.is_demo == true`) `now_utc >= user.created_at + 1 hour` MUST be rejected with `401 Unauthorized`.
   - When a presented `RefreshToken` has `revoked_at IS NOT NULL` and `family_id IS NOT NULL`, `/auth/refresh` MUST immediately revoke every still-active `RefreshToken` sharing that `family_id` (`UPDATE refresh_tokens SET revoked_at = now_utc WHERE family_id = :fid AND revoked_at IS NULL`), commit that revocation, emit `auth.refresh.family_revoked` (when >= 1 active sibling was revoked) and `auth.refresh.failed` (`reason="token_revoked"`), and reject with `401 Unauthorized` (`AUTH_TOKEN_REVOKED`).
4. **Bounded Renewal (added 2026-12-22)**: `POST /api/v1/auth/refresh` MUST be rate-limited to **60 requests/hour/IP** (`429 Too Many Requests`, `AUTH_RATE_LIMITED`, with `Retry-After` header), because every renewal inserts a row that is retained for days. `POST /api/v1/auth/change-password` MUST be rate-limited to **5 requests/hour/IP** (`PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR`, `429 Too Many Requests`, `AUTH_RATE_LIMITED`). `POST /api/v1/auth/logout` and `POST /api/v1/auth/logout-all` are intentionally not rate-limited: neither inserts rows, and emergency sign-out MUST never be blocked.

---

### 2.3 `AuditJob` (`audit_jobs`)

Represents an asynchronous spreadsheet ingestion and deterministic statistical auditing task linked to an owning `User` (or flagged as a preloaded read-only sample job visible to `is_demo = true` sessions).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Globally unique identifier for the audit job. |
| `user_id` | `UUID?` | `UUID` (Nullable FK -> `users.id`, `ON DELETE CASCADE`, `INDEX`) | No | `NULL` | Reference to the owning `User` (`NULL` only for shared demo sample jobs where `is_sample = true`). |
| `is_sample` | `Boolean` | `BOOLEAN` (`INDEX`) | Yes | `false` | `true` for preloaded read-only recruiter demo sample jobs; `false` for user-uploaded jobs. |
| `filename` | `String` | `VARCHAR(255)` | Yes | — | Sanitized display filename (`basename`, max 255 characters). |
| `file_format` | `AuditFileFormat` | `VARCHAR(16)` | Yes | — | Validated container format (`CSV` or `XLSX`). |
| `file_size_bytes` | `Integer` | `BIGINT` | Yes | — | Uploaded spreadsheet size in bytes (`1..26,214,400` standard; `1..5,242,880` demo). |
| `status` | `AuditJobStatus` | `VARCHAR(32)` (`INDEX`) | Yes | `'PENDING'` | Lifecycle state (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`). |
| `key_columns` | `List[String]?` | `JSONB` (Nullable) | No | `NULL` | Optional caller-supplied list of trimmed column names from `POST /api/v1/audits` for partial duplicate detection; persisted on the job so background worker queue messages carry only `job_id`. |
| `row_count` | `Integer?` | `INTEGER` (Nullable) | No | `NULL` | Total non-blank data rows parsed from the spreadsheet (excluding the header and blank rows; set upon `COMPLETED`). |
| `column_count` | `Integer?` | `INTEGER` (Nullable) | No | `NULL` | Total columns parsed from the spreadsheet (set upon `COMPLETED`). |
| `anomaly_count` | `Integer` | `INTEGER` | Yes | `0` | Total number of anomalies detected across the dataset. |
| `row_index_basis` | `AuditRowIndexBasis` | `VARCHAR(16)` (`NOT NULL`, `server_default='DATA_ROW'`, `CHECK`) | Yes | `'DATA_ROW'` | Internal persistence metadata (not exposed in `AuditJobResponse`) recording whether persisted `Anomaly.row_index` values use legacy 1-based data-row numbering (`'DATA_ROW'`) or 1-based physical spreadsheet row numbering (`'PHYSICAL'`). |
| `metadata_summary` | `AuditMetadataSummary?` | `JSONB` (Nullable) | No | `NULL` | Structured column profiles, Benford's Law Chi-square distributions, key columns used, and exact aggregate anomaly counts by type and severity. |
| `executive_report` | `ExecutiveReport?` | `JSONB` (Nullable) | No | `NULL` | Cached English AI-assisted (or deterministic fallback) executive financial risk synthesis reconciled 1:1 against `metadata_summary` (Feature 003). |
| `executive_report_pt_br` | `ExecutiveReport?` | `JSONB` (Nullable) | No | `NULL` | Cached Brazilian Portuguese (`pt-BR`) AI-assisted (or deterministic fallback) executive financial risk synthesis reconciled 1:1 against `metadata_summary` (expand-only migration `0008`; deferred on list/status/report queries). |
| `executive_report_generated_at` | `TimestampUTC?` | `TIMESTAMPTZ` (Nullable) | No | `NULL` | UTC timestamp when the English `executive_report` was last synthesized or force-regenerated (Feature 003; untouched by `executive_report_pt_br` writes). |
| `export_storage_key` | `String?` | `VARCHAR(512)` (Nullable) | No | `NULL` | Server-generated storage key (`{job_id}.export.xlsx`) for the cached multi-sheet highlighted Excel export workbook (Feature 003). |
| `error_message` | `String?` | `TEXT` (Nullable) | No | `NULL` | User-safe diagnostic failure reason populated only when `status = 'FAILED'`. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Creation timestamp in UTC. |
| `updated_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Last modification timestamp in UTC. |
| `completed_at` | `TimestampUTC?` | `TIMESTAMPTZ` (Nullable) | No | `NULL` | UTC timestamp when processing finished (`COMPLETED` or `FAILED`). |

#### `AuditJob` Business Invariants
1. **Tiered Upload Size, Row & Column Guardrails**:
   - Standard users (`is_demo = false`) may upload `.csv` or `.xlsx` files up to **25 MB** (`26,214,400` bytes), **100,000** non-blank data rows, **250,000** physical rows (`MAX_PHYSICAL_ROWS_STANDARD = 250_000`, bounding CPU on blank/styled filler rows), and **100** columns (`MAX_COLUMNS_STANDARD = 100`).
   - Demo users (`is_demo = true`) may upload `.csv` or `.xlsx` files up to **5 MB** (`5,242,880` bytes), **25,000** non-blank data rows, **62,500** physical rows (`MAX_PHYSICAL_ROWS_DEMO = 62_500`), and **50** columns (`MAX_COLUMNS_DEMO = 50`).
   - Uploads exceeding the size limit MUST be rejected synchronously with `413 Content Too Large` (`AUDIT_FILE_TOO_LARGE`).
   - Uploads that fail binary magic-byte checks, exceed the XLSX uncompressed size cap (`250 MiB`), or are detected as empty/exceeding the row, physical-row, or column limit during synchronous pre-flight inspection MUST be rejected with `422 Unprocessable Content` (`AUDIT_FILE_INVALID`). Spreadsheets whose row limit violation, physical-row limit violation, column limit violation, or empty data table is discovered during asynchronous worker parsing MUST transition `AuditJob.status` to `'FAILED'` with a clear user-safe `error_message` (e.g., `"Spreadsheet exceeds the maximum allowed column limit of 100 columns for standard accounts."` or `"Spreadsheet exceeds the maximum allowed physical row limit of 250,000 rows for standard accounts."`).
2. **Magic-Byte, Container & CSV Delimiter Verification**:
   - File format MUST be verified via binary magic bytes (`UTF-8`/`latin-1` printable text stream without NUL/binary signatures for `.csv`; `PK\x03\x04` ZIP signature containing valid OOXML `[Content_Types].xml` and `xl/worksheets/sheet*.xml` with uncompressed size $\le 250\text{ MiB}$ for `.xlsx`).
   - **CSV Delimiter Auto-Detection**: The CSV parser MUST inspect the first `4,096` characters of decoded text using `csv.Sniffer().sniff(sample, delimiters=",;\t")` to support standard comma-separated (`,`), European/ERP semicolon-separated (`;`), and tab-separated (`\t`) exports, falling back deterministically to `","` (`csv.excel`) when `csv.Error` occurs (e.g., single-column CSV files).
   - **Per-Column Number Format Inference (CSV & XLSX Text Cells, amended 2026-12-24)**:
     - Every column's non-missing, non-formula text cells (in `.csv` files and text-typed cells in `.xlsx` workbooks; native Excel numeric cells need no format inference) are parsed in one consistent decimal format—**point** (`1,234.56`) or **comma** (`1.234,56`)—determined from the column's own values:
       - Fits only one format → parsed in that format.
       - Fits both formats with no thousands/decimal separator (`850`) → identical numeric value either way.
       - Fits both formats with separators (`1.500`, `1,500`) → **comma** if at least one other column in the file fits only comma AND zero columns fit only point; otherwise **point** (preserving English behavior).
       - Fits neither format (e.g., mixes `1.245,80` and `1,245.80` in the same column, or contains non-numeric text such as `10.0.0.1`, `31.12.2026`, `123.456.789-01`, `1.2.3`) → column stays text (`CATEGORICAL`), and column scanning stops at the first cell fitting neither format.
     - A thousands group MUST never start with zero (`[1-9]\d{0,2}`), so `0,123` is parsed as `0.123` (comma-only) and `0.123` is parsed as `0.123` (point-only).
     - `R$` joins `$`, `€`, `£`, `¥`; optional spaces (including NBSP `U+00A0`) may follow the currency symbol; currency may precede or follow the sign (mutually exclusive, so `-R$-1` is rejected, while `-R$ 1.245,80` and `R$ -1.245,80` both parse); and a currency symbol with a lone `-` (`R$ -`, Excel's accounting zero) parses as `0.0` in both formats.
     - Findings preserve the original cell text in `observed_value` (e.g., `1.245,80`), while `details` and thresholds remain canonical numbers.
   - **Header Sanitization, Formula Neutralization & XLSX Formula Policy**:
     - Column headers MUST be trimmed, stripped of control characters, assigned fallback names (`column_{i}`) when blank or matching `Unnamed: {n}`, and deterministically disambiguated while preserving original casing (`_2`, `_3`, e.g., `["Amount", "Amount"] -> ["Amount", "Amount_2"]`) for audit traceability against source documents.
     - Headers starting with executable formula prefixes MUST be neutralized by prepending a single quote (`'`) per OWASP CSV Injection guidelines (avoiding silent character stripping or column renaming) and recorded as `FORMULA_INJECTION` anomalies (`row_index = NULL`, `severity = 'CRITICAL'`).
     - **Formula Injection vs. Ledger Balances & Legitimate XLSX Formulas**:
       - In `.csv` files, and in `.xlsx` string cells or formula cells containing untrusted/external execution vectors, cells or headers starting with spreadsheet formula triggers (`=`, `+`, `-`, `@`, including after leading whitespace, `\t`, `\r`, or `\n`) followed by executable syntax (such as alphanumeric characters, cell references, function names, or operators like `--125`, `=1+1`, `+cmd`, `-2+3`, `@SUM(A1)`) MUST be recorded as `FORMULA_INJECTION` anomalies and neutralized by prefixing `'`.
       - **GAAP/IFRS Zero-Balance & Signed Number Exemption**: Isolated `-` or `+` cells, `-`/`+` followed strictly by whitespace (standard zero-balance placeholders in GAAP/IFRS general ledgers), and valid signed numeric/currency literals in either point or comma format (e.g., `-125.50`, `- 125.50`, `-$1,200.00`, `+12.5%`, `-1.245,80`, `- 1.245,80`, `-R$ 1.245,80`, `+12,5%`—admitting only digits, valid separators, one optional currency symbol with required mantissa digits, optional exponent, and `%`, never executable payloads like `-1.245,80+A1`, `-1,2,3`, `-R$A1`, `+R$`, or `=1.245,80`) MUST NOT trigger `FORMULA_INJECTION` findings or be prefixed with `'`.
     - **XLSX Benign Standard Formula vs. Dangerous Injection Distinction**: For `.xlsx` workbooks, standard in-sheet computational formulas (`=SUM(...)`, `=ROUND(...)`, `=IF(...)`, `=VLOOKUP(...)`, arithmetic cell references like `=A2*B2`) are legitimate spreadsheet constructs and MUST NOT be flagged as `FORMULA_INJECTION` unless they contain dangerous external/command/network vectors: Dynamic Data Exchange (DDE) pipe/bang syntax (`|` or `!` paired with program/topic invocation, or leading command execution prefixes such as `=cmd`, `=powershell`, `=msexe` — never flagging ordinary quoted string literals like `=VLOOKUP("cmd",A:B,2)`), dangerous external/system functions (`WEBSERVICE`, `FILTERXML`, `HYPERLINK`, `CALL`, `REGISTER`, `REGISTER.ID`, `EXEC`, `SYSTEM`, `SHELL`, `RTD`, `INFO`, `IMAGE`, `_xlfn.IMAGE`), or external workbook/URI references (`http://`, `https://`, `ftp://`, `file://`, `\\`, or any `[` remaining after setting aside recognized in-workbook structured references and properly paired double-quoted string literals). Well-formed in-workbook Excel Table structured references (`Table1[Amount]`, `Table1[@Amount]`, `Table1[[#This Row],[Amount]]`, `Table1[[Jan]:[Feb]]`, `[@Amount]`, escaped brackets such as `Table1[Net '[USD']]`) and `[` inside properly paired double-quoted string literals (e.g., `TEXT(A2,"[h]:mm")`, `TEXT(A2,"[$-416]dd/mm/yyyy")`) are benign, subject to fail-safe exclusions: (a) formulas calling `INDIRECT` (including `_xlfn.INDIRECT`) MUST NOT exempt `[` inside string literals, (b) external workbook links (`[1]Sheet1!A1`, `'[1]Q1 Rates'!B2`, `[book.xlsx]Sheet1!A1`), external Table references (`[1]!Rates[rate]`, `Book.xlsx!Table1[Amount]`, `'Book.xlsx'!Table1[Amount]`), any `[` inside a single-quoted sheet/path reference, any structured-reference lookalike preceded by `!` or immediately followed by `!`, `'`, or an identifier, and any unrecognized `[` MUST remain flagged as `CRITICAL`, and (c) in `.csv` files every formula remains `CRITICAL`. When an `.xlsx` workbook contains cached formula values (`data_only=True`), benign formulas evaluate to their cached numeric/scalar values for statistical profiling, while benign formulas whose cached XML element is an explicit empty string (`<c t="str"><f>...</f><v></v></c>`, e.g., `=IF(cond, value, "")`) MUST be treated as missing (`None` / `MISSING_VALUE`) rather than turning numeric columns into `CATEGORICAL` (uncached formulas written without `t="str"` remain inert text). Dangerous formulas are always flagged as `FORMULA_INJECTION` (`severity = 'CRITICAL'`).
     - **Excel Error Values as Missing Values (amended 2026-12-24)**: Whole-cell Excel formula error literals—English (`#NULL!`, `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#NUM!`, `#N/A`, `#SPILL!`, `#CALC!`) and Portuguese CSV exports (`#N/D`, `#VALOR!`, `#NOME?`, `#NÚM!`, `#NULO!`, `#DESPEJAR!`)—MUST be treated as missing values during column type inference, statistical profiling, and partial-duplicate key matching so a broken formula cell never silently turns a numeric column into `CATEGORICAL`. Each such cell in a non-empty column MUST emit a `MISSING_VALUE` anomaly (`severity = 'LOW'`) whose `observed_value` records the literal error token itself (e.g., `#DIV/0!`, `#N/A`, `#VALOR!`) rather than `(blank)`, while blank cells and generic NA text markers (`N/A`, `NULL`, `NaN`, etc.) continue to record `(blank)`.
4. **Tenant Isolation & Demo Sample Visibility**:
   - Standard users (`is_demo = false`) MUST only list, poll, retrieve, generate executive reports for, or export `AuditJob` records where `audit_job.user_id == current_user.id`.
   - Demo users (`is_demo = true`) MAY access, generate executive reports for, and export `AuditJob` records where `audit_job.user_id == current_user.id OR audit_job.is_sample == true` (including the 2 preloaded sample audits: `Q3_2026_Accounts_Payable_Ledger.xlsx` and `FY2026_Travel_Expense_Reimbursements.csv`).
   - Any unauthorized or unrecognized job lookup across `/api/v1/audits/{job_id}`, `/report`, `/executive-report`, or `/export` MUST return `404 Not Found` (`AUDIT_JOB_NOT_FOUND`).
   - Any request to `/executive-report` or `/export` on an accessible `AuditJob` whose status is not `'COMPLETED'` (`'PENDING'`, `'PROCESSING'`, or `'FAILED'`) MUST return `409 Conflict` (`AUDIT_JOB_NOT_COMPLETED`).
5. **Source Spreadsheet Retention for Highlighted Export**:
   - When `process_audit_job` transitions an `AuditJob` to `'COMPLETED'`, the validated source file (`{job_id}.{csv|xlsx}`) MUST be retained in `StorageProvider` (`LocalStorageProvider` in `ENV=local`; `GCSStorageProvider` with 30-day lifecycle in `ENV=production`) so `GET /api/v1/audits/{job_id}/export` can render the full dataset grid in `Highlighted Audited Data`. When an `AuditJob` transitions to `'FAILED'`, the source file MUST be deleted immediately—subject to the guarded cleanup rules in §2.9 so that a worker or dispatch-failure handler that loses a race (e.g., post-commit cancellation/failure or a lost Cloud Tasks reply after the job was already claimed or completed) or cannot confirm the persisted row state MUST NOT delete the source file. For shared sample jobs (`is_sample = true`), source spreadsheet bytes are deterministically reconstructed in memory via `demo_seed.py` whenever not present on disk.
6. **Physical Row Indexing, Expand-Only Migration & Accepted Rollback Risk (amended 2026-12-24)**:
   - Newly completed `AuditJob` records and v2 demo samples (`SAMPLE_SEED_VERSION = 2`) MUST persist 1-based physical source row numbers in `Anomaly.row_index` and set `AuditJob.row_index_basis = 'PHYSICAL'`. Pre-existing `AuditJob` records (retained up to `30` days under §2.9) retain `row_index_basis = 'DATA_ROW'`.
   - `row_index_basis` is introduced via an expand-only Alembic migration (`0007`, `VARCHAR(16) NOT NULL DEFAULT 'DATA_ROW'` with `CHECK (row_index_basis IN ('DATA_ROW', 'PHYSICAL'))`, `ck_audit_jobs_row_index_basis`) and is kept internal to persistence (not exposed in `AuditJobResponse`).
   - **Rolling-Deploy Consistency**: Both the SQL `server_default` and the SQLAlchemy ORM `default` MUST remain `'DATA_ROW'`; ONLY the worker's completion `UPDATE` (`_complete`, transitioning `PROCESSING -> COMPLETED`) and `demo_seed.py` write `row_index_basis = 'PHYSICAL'`. This guarantees consistency across all four API/worker revision pairings during a rolling deploy.
   - **Accepted Rollback Trade-Off**: If production traffic is explicitly rolled back to a pre-C3 revision after C3 has completed `'PHYSICAL'` jobs, that older revision does not read `row_index_basis` and interprets `Anomaly.row_index` as a 1-based data-row position; any uncached export generated *during* that rollback window will shift Sheet 2 (`Highlighted Audited Data`) highlights down by one or more rows. Pre-C3 jobs and already-cached exports are unaffected; this narrow rollback-window risk is explicitly accepted.
7. **Storage Failure Semantics (added 2026-12-26)**:
   - All `StorageProvider` operations (`save`, `read`, `delete`, `signed_download_url`) MUST normalize non-missing storage failures to `OSError` (keeping `FileNotFoundError` for missing objects).
   - If storing the validated upload fails during `POST /api/v1/audits`, the API MUST log the failure, persist no `AuditJob` row, and return `503 Service Unavailable` (`STORAGE_UNAVAILABLE`) with the fixed user-safe `detail` (`"File storage is temporarily unavailable. Please try again in a moment."`) naming no bucket or storage key.
   - If the subsequent database insert fails and deleting the orphaned upload file also fails, the delete error MUST be logged without masking the database error.

---

### 2.4 `Anomaly` (`anomalies`)

Represents a single deterministic statistical or structural anomaly detected within an `AuditJob`.

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Unique identifier for the anomaly record. |
| `audit_job_id` | `UUID` | `UUID` (FK -> `audit_jobs.id`, `ON DELETE CASCADE`, `INDEX`) | Yes | — | Reference to the parent `AuditJob`. |
| `anomaly_type` | `AnomalyType` | `VARCHAR(32)` (`INDEX`) | Yes | — | `BENFORD_VIOLATION`, `OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`, `DUPLICATE_EXACT`, `DUPLICATE_PARTIAL`, `FORMULA_INJECTION`, `MISSING_VALUE`. |
| `severity` | `AnomalySeverity` | `VARCHAR(16)` (`INDEX`) | Yes | — | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`. |
| `row_index` | `Integer?` | `INTEGER` (Nullable, `CHECK (row_index >= 1)`) | No | `NULL` | 1-based physical row number in the source spreadsheet, counting the header and any leading or intervening blank rows (in CSV, each `csv.reader` record counts as 1 row, including the header and blank lines, even when quoted fields contain embedded line breaks). `NULL` for column-wide findings (`BENFORD_VIOLATION`, `EMPTY`-column `MISSING_VALUE`) and header `FORMULA_INJECTION`. Legacy pre-C3 jobs (`row_index_basis = 'DATA_ROW'`) store 1-based data-row positions, so `row_index >= 1` is preserved. |
| `column_name` | `String?` | `VARCHAR(255)` (Nullable) | No | `NULL` | Sanitized column name (`NULL` for full-row `DUPLICATE_EXACT` findings). |
| `observed_value` | `String` | `TEXT` | Yes | — | Formula-neutralized string representation of the observed cell, key tuple, or distribution summary. |
| `expected_or_threshold` | `String` | `TEXT` | Yes | — | Expected reference, fence bound, critical value, or first-seen row reference. |
| `details` | `Dict?` | `JSONB` (Nullable) | No | `NULL` | Structured mathematical context (`chi_square`, `p_value`, `modified_z_score`, `iqr_lower`, `iqr_upper`, `duplicate_row_indices`). |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Creation timestamp in UTC. |

#### `Anomaly` Business Invariants
1. **Deterministic Statistical Thresholds**:
   - `BENFORD_VIOLATION`: Evaluated on numeric columns with $\ge 30$ positive finite values ($x > 0$) across leading digits `1`–`9` ($df = 8$) that are NOT excluded as identifier/sequential columns:
     - **Identifier, Party & Arithmetic Sequence Suppression**: Header tokenization MUST strip Unicode diacritics (NFKD decomposition, removing combining marks) prior to token matching so accented Portuguese headers (`preço`, `número`, `competência`, `líquido`) match their ASCII base tokens. Numeric columns whose sanitized header tokens match `IDENTIFIER_TOKENS` (English: `id`, `uuid`, `code`, `invoice`, `inv`, `transaction`, `txn`, `ref`, `reference`, `number`, `num`, `no`, `sku`, `email`, `po`, `voucher`, `check`, `seq`, `line`; Portuguese: `numero`, `nota`, `nf`, `nfe`, `fatura`, `pedido`, `documento`, `doc`, `boleto`, `cheque`), `PARTY_TOKENS` (`account`, `conta`, `cpf`, `cnpj`, `codigo`, `cod`, `matricula`), or `TEMPORAL_TOKENS` (English: `date`, `time`, `dt`, `created`, `updated`, `timestamp`, `posted`, `due`, `period`, `year`, `month`, `day`; Portuguese: `data`, `hora`, `mes`, `ano`, `dia`, `periodo`, `vencimento`, `emissao`, `competencia`) **unless** the header is a monetary column (contains at least one token from `MONETARY_TOKENS`—including `PORTUGUESE_MONETARY_TOKENS = {"valor", "montante", "preco", "custo", "saldo", "pagamento", "receita", "despesa", "debito", "credito", "liquido", "bruto", "tarifa", "imposto", "desconto", "juros", "multa", "reais"}`—and zero tokens from `MONETARY_EXCLUSION_TOKENS`, which adds Portuguese `codigo`, `cod`, `numero`, `data`, `hora`, `mes`, `ano`, `dia`, `periodo`, `cpf`, `cnpj`, `centro`, `quantidade`, `qtd`, `taxa`, `percentual`, `aliquota`, e.g., `invoice_amount`, `amount_due`, `account_balance`, `valor_nota`, `valor_liquido`), OR whose positive values form an exact or near-exact arithmetic sequence (e.g., `1000, 1001, 1002...` where consecutive differences in row order are constant and non-zero, OR across sorted unique values with unique ratio $\ge 0.9$ where $\ge 95\%$ of consecutive steps equal the positive modal step), are marked `eligible = false` and `status = 'INSUFFICIENT_SAMPLE_SIZE'` (with `chi_square = None`, `p_value = None`, `conforms = None`) and MUST NOT emit `BENFORD_VIOLATION` anomalies.
     - Eligible columns are flagged when $\chi^2 > 15.507313$ ($p < 0.05$).
   - `OUTLIER_IQR`: Evaluated on numeric columns with $\ge 4$ non-null values when $\text{IQR} > 0$; flagged when $x_i < Q_1 - 1.5 \times \text{IQR}$ or $x_i > Q_3 + 1.5 \times \text{IQR}$.
   - `OUTLIER_MODIFIED_ZSCORE`: Flagged when MAD-based $|M_i| = |0.6745 \times (x_i - \text{median}) / \text{MAD}| > 3.5$ (or standard $|Z_i| > 3.0$ fallback when $\text{MAD} == 0$ and $\sigma > 0$).
   - `DUPLICATE_EXACT` & `DUPLICATE_PARTIAL`: Exact full-row duplicates and partial composite-key duplicates using optional user-supplied `key_columns` (never dropped) or deterministic identifier-column heuristic fallback (`IDENTIFIER_TOKENS | PARTY_TOKENS` while explicitly excluding columns whose NFKD-normalized header tokens intersect `TEMPORAL_TOKENS` or whose `inferred_type` is `DATETIME`, `BOOLEAN`, or `EMPTY`, or whose numeric values hold fractions). **Party-Only Key Suppression (amended 2026-12-24)**: Any header whose tokens intersect `PARTY_TOKENS` (`account`, `conta`, `cpf`, `cnpj`, `codigo`, `cod`, `matricula`) is classified as a party key regardless of other tokens it contains (e.g., `numero_conta`, `account_no`). Inferred party keys participate in composite keys alongside at least one non-party document key (`número NF` + `CNPJ`, `Txn Ref` + `Account-No`), but if every inferred candidate key is a party column (zero document keys, e.g., `conta`, `account`, `CNPJ`, `número da conta` alone), all inferred keys MUST be dropped so general ledgers do not emit false partial duplicates per repeating account or party.
2. **Capped Relational Storage (`1,000` rows/job)**:
   - At most `1,000` `Anomaly` rows are persisted per `AuditJob` (ordered deterministically by severity descending, `row_index` ascending, `column_name` ascending, `anomaly_type` ascending), while exact aggregate totals are always stored in `AuditJob.metadata_summary`.
3. **Uniform Row Numbering Across Findings & AI Context (amended 2026-12-24)**:
   - Every row reference emitted for an `AuditJob`—`Anomaly.row_index`, duplicate prose (`"Same values as row N in every column"`, `"Unique key (first seen at row N)"`), `details.first_row_index`, `details.duplicate_row_indices`, Vertex AI prompts, and the executive report numeral guard—MUST use the exact same 1-based physical row numbering (leaving `AuditJob.row_count` and `missing_ratio` scoped to non-blank data rows, and `FlaggedTransactionAnomaly.row_index` in §2.8 scoped to 1-based submitted batch list position).

---

### 2.5 `ExecutiveReport` (`AuditJob.executive_report` / `AuditJob.executive_report_pt_br` JSONB)

Represents the structured executive financial narrative synthesizing findings across the 7 anomaly classes for a `COMPLETED` `AuditJob`, cached independently per prose language (`en` in `executive_report`, `pt-BR` in `executive_report_pt_br`).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `job_id` | `UUID` | `JSONB` field | Yes | — | Matches the parent `AuditJob.id`. |
| `language` | `ProseLanguage` | `JSONB` field | Yes | `'en'` | Language the prose fields are written in (`'en'` or `'pt-BR'`). Cached reports stored before migration `0008` default to `'en'`; deterministic fallbacks are always `'en'`. |
| `executive_summary` | `String` | `JSONB` field | Yes | — | Board-level narrative (`20..4,000` chars) synthesizing audit findings and compliance exposures. |
| `total_calculated_financial_exposure` | `Float` | `JSONB` field | Yes | `0.0` | Deterministic monetary sum (`>= 0.0`, rounded to 2 decimal places) of `abs(value)` across deduplicated anomalous rows (`OUTLIER_IQR`, `OUTLIER_MODIFIED_ZSCORE`) targeting the primary `exposure_column` (`0.0` when `exposure_column` is `NULL` or no outlier findings exist on that column). |
| `exposure_currency` | `String` | `JSONB` field | Yes | `'USD'` | ISO currency code (`3..8` chars) inferred from `exposure_column` header tokens/symbols: explicit tokens (`EUR`, `GBP`, `BRL`, `USD`) and symbols (`€`, `£`, `r$`, `us$`, `$`) take precedence; otherwise a monetary column containing a token in `PORTUGUESE_MONETARY_TOKENS` infers `'BRL'`, defaulting to `'USD'`. |
| `exposure_column` | `String?` | `JSONB` field | No | `NULL` | Sanitized name of the primary numeric monetary column (`inferred_type == 'NUMERIC'`) selected in left-to-right column order (`NULL` only if no monetary column exists in the dataset; populated even on 0-anomaly clean audits when a monetary column is present). |
| `total_anomalies` | `Integer` | `JSONB` field | Yes | — | Exact total anomaly count across the dataset (`== metadata_summary.total_detected_anomalies`). |
| `severity_breakdown` | `ExecutiveSeverityBreakdown` | `JSONB` field | Yes | — | Exact integer counts for `CRITICAL`, `HIGH`, `MEDIUM`, and `LOW` anomalies reconciled 1:1 against `metadata_summary.anomaly_counts_by_severity`. |
| `key_patterns` | `List[ExecutiveKeyPattern]` | `JSONB` field | Yes | `[]` | `0..10` structured pattern findings across the 7 anomaly classes (`anomaly_type`, `severity`, `affected_columns`, `anomaly_count`, `headline`, `narrative`, `financial_risk_impact`). |
| `priority_remediation_actions` | `List[ExecutiveRemediationAction]` | `JSONB` field | Yes | — | `1..10` ordered internal control remediation actions (`priority` in `IMMEDIATE`, `SHORT_TERM`, `MEDIUM_TERM`; `control_area`; `action`). |
| `model_name` | `String` | `JSONB` field | Yes | — | Model identifier (e.g., `"gemini-4-hydrogen"` or `"deterministic-fallback-v1"`). |
| `is_fallback` | `Boolean` | `JSONB` field | Yes | `false` | `true` when produced by the deterministic fallback synthesizer; `false` when produced by Vertex AI. |
| `generated_at` | `TimestampUTC` | `JSONB` field | Yes | `now() UTC` | UTC timestamp when this report was synthesized. |

#### `ExecutiveReport` Business Invariants
1. **Zero Raw Math in the LLM & Mandatory Deterministic Reconciliation**:
   - `total_calculated_financial_exposure`, `total_anomalies`, `severity_breakdown` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`), and per-pattern `anomaly_count` MUST be computed deterministically in Python from `AuditJob.metadata_summary` and persisted `Anomaly` records, and MUST overwrite any LLM-emitted numbers prior to persistence or return.
   - **Prompt Number Normalization & Ground-Truth Parity (amended 2026-12-24)**: For outlier findings whose cell `observed_value` is not an unambiguous English-formatted number matching `details.value` (including Brazilian-formatted cells like `1.245,80` and format-ambiguous cells like `3.450`), the prompt MUST pass the parsed numeric value (`1245.8`, `3450.0`) in `top_findings` so the model always reads canonical JSON numbers, and the numeral guard's ground-truth extraction MUST scan `_prompt_observed_value(finding)` rather than raw `finding.observed_value`.
   - **Language-Aware Numeral Guard (amended 2026-12-24)**: Model prose MUST be checked by the numeral guard table matching the requested `language` (`en` or `pt-BR`) before returning or persisting; any unverified figure or any figure formatted in the other language's number convention (e.g., `9.999.999,99`, `1.245,80`, `45,5%`, `1.234.567`, or other-format thousands like `10.000` in `en` prose; `US$ 1,245.80`, `45.5%`, `1245.80`, `0.123`, or `10,000` in `pt-BR` prose) MUST be refused and fall back to the deterministic engine. Three-decimal figures are verified to the third decimal place (`±0.0005`) rather than one cent, and formatted Brazilian tax IDs (CNPJ/CPF) are masked as identifiers in both languages. The `pt-BR` guard table uses comma-decimal / dot-thousands parsing (`(?:[1-9]\d{0,2}(?:\.\d{3})+|\d+)(?:,\d+)?`), Portuguese magnitudes (`mil`, `milhar`, `milhares`, `milhão`, `milhões`, `mi`, `bilhão`, `bilhões`, `bi`, `trilhão`, `trilhões`, `tri`, plus compact `K`/`M`/`MM`/`B`/`BN`), Portuguese horizons (`dias`, `semanas`, `meses`, `mês`, `horas`, `h`, `minutos`, `min`, `m`, admitting `[/-]` and `\s+a\s+` ranges with standard horizons and small integers `0..10` such as `"5 a 15 dias"` and `"45 a 180 dias"`), Portuguese fiscal years (`exercício (fiscal|social) (de) YYYY`, `ano fiscal/calendário (de) YYYY`, `FY`/`AF`/`EF`), Brazilian calendar dates (`DD/MM/YYYY`), and Portuguese structural labels (`Nível`/`Fase`/`Seção`/`Anexo`/`Apêndice`/`Camada`/`Etapa`/`Tier` + `\d+[A-Za-z]`), keeping the same quantitative tolerances as `en`.
2. **Idempotent Per-Language Caching & `force=true` Rate Limiting**:
   - `GET /api/v1/audits/{job_id}/executive-report?force=false&language=en` (defaults `force=false`, `language=en`) reads and caches `en` reports in `AuditJob.executive_report` and `pt-BR` reports in `AuditJob.executive_report_pt_br`. Requesting one language MUST never return or overwrite the other language's column.
   - When `force=false`, a valid cached report in the requested language's column MUST be returned immediately without invoking Vertex AI or consuming rate-limit quota.
   - Initial uncached generations and explicit `?force=true` regenerations MUST be guarded by a sliding-window IP rate limit of **10 requests/hour/IP** (`429 Too Many Requests`, `AUDIT_REPORT_RATE_LIMITED`, with `Retry-After` header).
   - **Shared samples (amended 2026-12-22, per-language 2026-12-24)**: when an `is_sample = true` job already holds a valid report with `is_fallback = false` in the requested language's column, `?force=true` MUST return that report without generating, spending the rate limit, or clearing `export_storage_key`. A sample whose saved report in that language is the deterministic fallback MAY still be regenerated. This supersedes the feature 003 clarification of 2026-11-05 on regenerating samples.
   - **Export Isolation for `pt-BR` Reports (amended 2026-12-24)**: Saving `AuditJob.executive_report_pt_br` MUST NOT modify `AuditJob.executive_report_generated_at` or clear `AuditJob.export_storage_key`.
3. **Resilience, Deterministic Fallback & Client-Side Localization**:
   - Vertex AI calls (defaulting to `gemini-4-hydrogen` via `VERTEX_MODEL_NAME` in `GCP_LOCATION=global` with `thinking_level=LOW` and `max_output_tokens=8192`; older `flash` models keep `thinking_budget=0`, and Gemini 4 Hydrogen fixes `temperature` at `1.0` so Python reconciliation and the numeral guard enforce mathematical accuracy) enforce a `35.0s` per-attempt timeout and up to `3` attempts with exponential backoff on transient `429`/`503`/timeout errors; if `VERTEX_AI_ENABLED=false`, all retries fail, or the numeral guard refuses the output, the deterministic fallback synthesizer MUST return a schema-valid `ExecutiveReport` with `is_fallback = true`, `model_name = "deterministic-fallback-v1"`, and `language = "en"` (the rules engine always writes English, and the Portuguese UI localizes both full deterministic reports and any deterministic fallback pattern inserted into a `pt-BR` AI report). Reaching the project's daily ceiling, or failing to reserve an attempt against it (§2.10), has the same outcome.
4. **A Saved AI Report Outlives a Fallback (amended 2026-12-22, per-language 2026-12-24)**:
   - Independently for each language column (`executive_report` for `en`, `executive_report_pt_br` for `pt-BR`), when that column already holds a valid cached `ExecutiveReport` with `is_fallback = false`, a generation that ends in the deterministic fallback for any reason (daily ceiling, Vertex AI outage or timeout, invalid response, numeral guard refusal) MUST NOT overwrite it, change `executive_report_generated_at`, or clear `export_storage_key`. The saved AI report for that language MUST be kept and returned, including under `?force=true` and when a concurrent request saved it meanwhile. The per-IP generation is not refunded.
   - The write of a fallback MUST therefore be conditional in the database (`is_fallback` absent or `true` on the target column). A cached fallback MAY be replaced by another fallback or by an AI report, and a cached payload that no longer validates MAY be replaced by either.

---

### 2.6 `AuditExportArtifact` (`{job_id}.export.xlsx`)

Represents the multi-sheet highlighted Excel workbook generated by OpenPyXL on `GET /api/v1/audits/{job_id}/export`:
1. **Three-Sheet Workpaper Structure**:
   - **Sheet 1 (`Executive KPI Dashboard`)**: Audit job metadata, KPI summary, `Severity Breakdown`, `Anomalies by Class`, `Benford's Law Analysis`, and `Executive Summary & Remediation`. The workbook stays in English: Sheet 1 quotes the cached English `AuditJob.executive_report`, or the deterministic English report when no English report exists; `AuditJob.executive_report_pt_br` never enters the export and never invalidates `export_storage_key`.
   - **Sheet 2 (`Highlighted Audited Data`)**: Full dataset grid (sanitized header on row 1 followed by retained non-blank data rows) with conditional severity fill/border styling (`CRITICAL > HIGH > MEDIUM > LOW` precedence) and embedded OpenPyXL `Comment` annotations on flagged cells/rows/headers. For `row_index_basis = 'PHYSICAL'` jobs, findings are matched against each retained data row's source physical row number (so highlights land on the exact data row even when blank rows in the source file are omitted from Sheet 2); for legacy `row_index_basis = 'DATA_ROW'` jobs, findings are matched against the 1-based data-row position (`1..row_count`).
   - **Sheet 3 (`Anomaly Findings Log`)**: Filterable table of persisted `Anomaly` records (`Rank`, `Severity`, `Anomaly Type`, `Row Index`, `Column Name`, `Observed Value`, `Expected / Threshold`).
2. **Mandatory Formula Injection Neutralization in Exported Workbooks**:
   - Every cell or header flagged as `FORMULA_INJECTION` or starting with an unescaped executable formula prefix (`=`, `+`, `-`, `@`, including dangerous `.xlsx` formulas such as `=cmd`, `=HYPERLINK(...)`, `=WEBSERVICE(...)`) MUST be written with a leading single quote (`'`) and explicit string data type (`data_type = "s"`) so the exported `.xlsx` workbook is 100% inert when opened in spreadsheet applications.
3. **Environment-Specific Delivery Contract & Storage Failure Semantics (amended 2026-12-26)**:
   - `ENV=production` / `ENV=staging`: Stored in Google Cloud Storage (`GCS_UPLOAD_BUCKET`) and delivered via `200 OK` (`application/json`, `AuditExportSignedUrlResponse`: `{download_url, expires_at, filename}`) containing a **60-second (`GCS_SIGNED_URL_EXPIRE_SECONDS = 60`, amended 2026-12-22) GCS Signed URL v4** (`GET`, `response_disposition='attachment; filename="<sanitized_stem>_audit_report.xlsx"'`). Returning the signed URL as JSON allows the SPA to trigger a direct browser download without cross-origin `307` redirects, `Origin: null` preflights, bucket CORS policies, or `Authorization` header leakage. When a cached or newly built workbook cannot be signed (or a newly built workbook cannot be cached), the API MUST fall back to delivering the workbook bytes directly via `200 OK` binary streaming (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `Content-Disposition`).
   - `ENV=local`: Stored via `LocalStorageProvider` and delivered via `200 OK` binary streaming (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `Content-Disposition: attachment; filename="<sanitized_stem>_audit_report.xlsx"`).
   - **Unreadable Storage vs. Missing Source**: If reading a cached workbook's bytes (after signing failed) fails, or reading a non-sample job's source spreadsheet fails with a storage error (distinct from `FileNotFoundError`), the API MUST return `503 Service Unavailable` (`STORAGE_UNAVAILABLE`) and MUST NEVER treat an unreadable source as missing or build/cache a workbook missing Sheet 2 (`Highlighted Audited Data`). Shared demo sample jobs (`is_sample = true`) reconstruct their source spreadsheet directly in memory without reading storage so they remain exportable during a storage outage.
4. **Bounded Downloads (added 2026-12-22)**: `GET /api/v1/audits/{job_id}/export` MUST be rate-limited to **10 requests/hour/IP** (`429 Too Many Requests`, `AUDIT_EXPORT_RATE_LIMITED`, with `Retry-After` header), counted after authentication and including cached workbooks, because storage bills the traffic of every signed URL.

---

### 2.7 `TransactionBatchEvaluation` (`transaction_batch_evaluations`)

Represents a submitted batch of financial transactions and its resulting deterministic + Vertex AI risk assessment (`Feature 004`).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Globally unique identifier for the batch evaluation (or deterministic UUID v5 for seeded demo samples). |
| `user_id` | `UUID?` | `UUID` (Nullable FK -> `users.id`, `ON DELETE CASCADE`, `INDEX`) | No | `NULL` | Owning `User` (`NULL` only for shared demo sample batches where `is_sample = true`). |
| `is_sample` | `Boolean` | `BOOLEAN` (`INDEX`) | Yes | `false` | `true` for preloaded read-only recruiter demo sample batches; `false` for user-submitted batches. |
| `batch_name` | `String` | `VARCHAR(255)` | Yes | — | Sanitized display label for the batch (`1..255` characters). |
| `status` | `BatchEvaluationStatus` | `VARCHAR(32)` (`INDEX`) | Yes | `'COMPLETED'` | Lifecycle state (`QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`). |
| `evaluation_mode` | `BatchEvaluationMode` | `VARCHAR(32)` | Yes | `'DETERMINISTIC_FALLBACK'` | `'INTELLIGENT'` when enriched by Vertex AI; `'DETERMINISTIC_FALLBACK'` when evaluated by the deterministic fallback engine. |
| `is_fallback` | `Boolean` | `BOOLEAN` | Yes | `true` | `true` when `evaluation_mode == 'DETERMINISTIC_FALLBACK'`; `false` when `evaluation_mode == 'INTELLIGENT'`. |
| `model_name` | `String` | `VARCHAR(128)` | Yes | `'deterministic-fallback-v1'` | Identifier of the model used (e.g., `"gemini-4-hydrogen"` or `"deterministic-fallback-v1"`). |
| `language` | `ProseLanguage` | `VARCHAR(8)` (`NOT NULL`, `server_default='en'`, `CHECK`) | Yes | `'en'` | Language the persisted `summary_narrative` and AI-enriched `explanation` prose are written in (`'en'` or `'pt-BR'`; expand-only migration `0008`, `ck_transaction_batch_evaluations_language`). Always `'en'` when `is_fallback = true`. |
| `currency` | `String` | `VARCHAR(8)` | Yes | `'USD'` | ISO 4217 currency code (`3..8` uppercase letters, e.g., `'USD'`, `'EUR'`, `'GBP'`, `'BRL'`). |
| `total_transactions` | `Integer` | `INTEGER` | Yes | — | Exact number of transactions in the submitted batch (`1..1,000`). |
| `total_monetary_volume` | `Float` | `DOUBLE PRECISION` | Yes | `0.0` | Deterministic sum (`>= 0.0`, rounded to 2 decimal places) of `abs(amount)` across all transactions in the batch. |
| `total_anomalous_exposure` | `Float` | `DOUBLE PRECISION` | Yes | `0.0` | Deterministic sum (`>= 0.0`, rounded to 2 decimal places) of `abs(amount)` across all flagged anomalous transactions in the batch. |
| `batch_risk_score` | `Float` | `DOUBLE PRECISION` | Yes | `0.0` | Overall batch risk score strictly clamped to `[0.0, 100.0]`. |
| `risk_tier` | `BatchRiskTier` | `VARCHAR(32)` | Yes | `'LOW'` | Derived risk tier (`LOW` for `0.0–19.99`, `MODERATE` for `20.0–49.99`, `ELEVATED` for `50.0–74.99`, `CRITICAL` for `75.0–100.0`). |
| `anomaly_count` | `Integer` | `INTEGER` | Yes | `0` | Exact number of `FlaggedTransactionAnomaly` records associated with this batch (`>= 0`). |
| `summary_narrative` | `String` | `TEXT` | Yes | `''` | Concise audit summary explaining the batch's risk posture and key findings, written in `language` (`'en'` or `'pt-BR'`). |
| `storage_key` | `String?` | `VARCHAR(512)` (Nullable) | No | `NULL` | Optional `StorageProvider` object key (`{batch_id}.batch.json`) storing raw transaction input for queued asynchronous Cloud Tasks execution. |
| `error_message` | `String?` | `TEXT` (Nullable) | No | `NULL` | User-safe diagnostic failure message populated only when `status = 'FAILED'`. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Creation timestamp in UTC. |
| `updated_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Last modification timestamp in UTC. |
| `completed_at` | `TimestampUTC?` | `TIMESTAMPTZ` (Nullable) | No | `NULL` | UTC timestamp when evaluation finished (`COMPLETED` or `FAILED`). |

---

### 2.8 `FlaggedTransactionAnomaly` (`flagged_transaction_anomalies`)

Represents an individual anomalous financial transaction entry identified within a `TransactionBatchEvaluation` (`Feature 004`).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
|----------|-------------|------------------|----------|---------|-------------|
| `id` | `UUID` | `UUID` (PK) | Yes | `uuid4()` | Unique identifier for the flagged transaction anomaly. |
| `batch_evaluation_id` | `UUID` | `UUID` (FK -> `transaction_batch_evaluations.id`, `ON DELETE CASCADE`, `INDEX`) | Yes | — | Reference to the parent `TransactionBatchEvaluation`. |
| `transaction_id` | `String` | `VARCHAR(128)` | Yes | — | Formula-neutralized caller transaction identifier (`1..128` chars). |
| `row_index` | `Integer` | `INTEGER` | Yes | — | 1-based position of the transaction within the submitted batch (`1..1,000`). |
| `anomaly_category` | `TransactionAnomalyCategory` | `VARCHAR(64)` | Yes | — | `AMOUNT_OUTLIER`, `DUPLICATE_TRANSACTION`, `ROUND_NUMBER_SPIKE`, `THRESHOLD_SPLITTING`, `SUSPICIOUS_DESCRIPTION_OR_INJECTION`. |
| `severity` | `AnomalySeverity` | `VARCHAR(16)` | Yes | — | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`. |
| `confidence_score` | `Float` | `DOUBLE PRECISION` | Yes | — | Quantitative confidence score strictly clamped to `[0.0, 1.0]` (rounded to 4 decimal places). |
| `amount` | `Float` | `DOUBLE PRECISION` | Yes | — | Monetary amount of the flagged transaction. |
| `counterparty` | `String` | `VARCHAR(255)` | Yes | — | Formula-neutralized counterparty, vendor, or merchant name. |
| `transaction_timestamp` | `String` | `VARCHAR(64)` | Yes | — | Sanitized transaction date/timestamp string. |
| `audit_flags` | `List[String]` | `JSONB` | Yes | `[]` | Non-empty list (`1..10` items) of explanatory audit flags (e.g., `["STATISTICAL_AMOUNT_OUTLIER_ZSCORE", "HIGH_VALUE_WIRE_SPIKE"]`). |
| `explanation` | `String` | `TEXT` | Yes | — | Audit explanation detailing why this transaction was flagged and the recommended verification step, written in the parent batch's `language` for AI-enriched entries (`'en'` for deterministic fallback entries and entries beyond the top-15 AI prompt cap). |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Creation timestamp in UTC. |

#### `TransactionBatchEvaluation` & `FlaggedTransactionAnomaly` Business Invariants
1. **Deterministic Baseline + Intelligent Enrichment & Score Clamping**:
   - Every submitted transaction batch (`1..1,000` entries) is first evaluated by the deterministic statistical/rule-based pre-scorer (`AMOUNT_OUTLIER`, `DUPLICATE_TRANSACTION`, `ROUND_NUMBER_SPIKE`, `THRESHOLD_SPLITTING`, `SUSPICIOUS_DESCRIPTION_OR_INJECTION`).
   - All quantitative totals (`total_transactions`, `total_monetary_volume`, `total_anomalous_exposure`, `anomaly_count`) are computed deterministically in Python.
   - `batch_risk_score` MUST be strictly clamped to `[0.0, 100.0]` (`0.0` when `anomaly_count == 0`), and every `FlaggedTransactionAnomaly.confidence_score` MUST be strictly clamped to `[0.0, 1.0]`.
2. **Vertex AI Resilience & Graceful Degradation**:
   - Vertex AI calls (defaulting to `gemini-4-hydrogen` via `VERTEX_MODEL_NAME` in `GCP_LOCATION=global` with `thinking_level=LOW` and `max_output_tokens=8192`; older `flash` models keep `thinking_budget=0`) enforce a `35.0s` per-attempt timeout and up to `3` attempts with exponential backoff on transient `429`/`503`/`504`/timeout errors; if `VERTEX_AI_ENABLED=false`, all retries fail, or the language-matched numeral guard refuses the output, the deterministic baseline assessment is persisted and returned with `evaluation_mode = 'DETERMINISTIC_FALLBACK'`, `is_fallback = true`, and `language = 'en'`. Reaching the project's daily ceiling, or failing to reserve an attempt against it (§2.10), has the same outcome.
   - **Single-Language Batch Persistence (amended 2026-12-24)**: A batch is written once in the submitter's requested `language` (`'en'` default, or `'pt-BR'`, carried in `QueuedBatchPayload` for `sync = false` with default `'en'` for payloads queued by an earlier revision) and stays in that language. When AI enrichment succeeds, `summary_narrative` and the top-15 enriched findings are validated by that language's numeral guard and persisted with `language` set to the requested language; any deterministic entries beyond the top 15 stay English and are localized client-side in `pt-BR`. When the batch degrades to deterministic fallback (or is clean), `language` is persisted as `'en'`.
3. **Tenant Isolation, Demo Sample Visibility & Rate Limiting**:
   - Standard users (`is_demo = false`) MAY only list or retrieve `TransactionBatchEvaluation` records where `user_id == current_user.id`.
   - Demo users (`is_demo = true`) MAY list and retrieve their own session's batch evaluations (`user_id == current_user.id`) AND the 2 preloaded sample batch evaluations (`is_sample == true`).
   - Any request for a non-existent `batch_id` or a `batch_id` belonging to another tenant MUST uniformly return `404 Not Found` (`BATCH_EVALUATION_NOT_FOUND`).
   - Batch evaluation submissions (`POST /api/v1/batches`) are rate-limited to **10 requests/hour/IP** (`429 Too Many Requests`, `BATCH_EVALUATION_RATE_LIMITED`, with `Retry-After` header).
4. **Storage Failure Semantics for Queued Batches (added 2026-12-26)**:
   - When `sync = false`, if storing `{batch_id}.batch.json` fails, the API MUST log the failure, persist no `TransactionBatchEvaluation` row, and return `503 Service Unavailable` (`STORAGE_UNAVAILABLE`) with the fixed user-safe `detail` (`"File storage is temporarily unavailable. Please try again in a moment."`). Synchronous evaluations (`sync = true`) do not touch storage and are unaffected.
   - If the subsequent database insert fails and deleting the orphaned payload also fails, the delete error MUST be logged without masking the database error.

---

### 2.9 Operational Lifecycle & Maintenance Invariants (`Feature 005`)

Serverless maintenance sweeps (`POST /api/v1/internal/maintenance/sweep`, OIDC-authenticated via Cloud Scheduler) enforce bounded database and local storage growth and recover stranded asynchronous work:

1. **Stranded Job & Batch Recovery**:
   - `AuditJob` rows in `PENDING` or `PROCESSING` whose `updated_at < now_utc - STALE_AUDIT_JOB_TIMEOUT_MINUTES` (default `30` minutes) MUST transition atomically to `FAILED` (`completed_at = now_utc`, user-safe `error_message = "Audit job timed out and was marked failed by system recovery."`) and have any leftover source upload file deleted.
   - `TransactionBatchEvaluation` rows in `QUEUED` or `RUNNING` whose `updated_at < now_utc - STALE_BATCH_EVALUATION_TIMEOUT_MINUTES` (default `15` minutes) MUST transition atomically to `FAILED` (`completed_at = now_utc`, user-safe `error_message = "Batch evaluation timed out and was marked failed by system recovery."`) and have any leftover `{batch_id}.batch.json` payload deleted.
   - **Resilient File Deletion (amended 2026-12-26)**: A storage failure (`OSError`, including normalized GCS errors) while deleting any stranded upload or batch payload MUST be logged and MUST NEVER abort the remainder of the maintenance sweep.
2. **Expired Demo User & Refresh Token Pruning**:
   - Demo `User` records (`is_demo = true`) whose `created_at < now_utc - DEMO_USER_RETENTION_HOURS` (default `2` hours, providing a 1-hour buffer beyond the 1-hour hard session TTL) MUST be deleted, cascading to their `refresh_tokens`, `audit_jobs`, `anomalies`, `transaction_batch_evaluations`, and `flagged_transaction_anomalies` via `ON DELETE CASCADE` (shared sample rows have `user_id = NULL` and are unaffected).
   - `RefreshToken` records where `expires_at < now_utc - REFRESH_TOKEN_RETENTION_DAYS` or `revoked_at < now_utc - REFRESH_TOKEN_RETENTION_DAYS` (default `7` days) MUST be deleted.
3. **Local Storage Age-Based Sweep (`ENV=local`)**:
   - In `ENV=local`, the maintenance sweep removes orphaned `.part` staging files older than `1` hour and completed/abandoned upload, export, or batch payload files older than `LOCAL_STORAGE_RETENTION_HOURS` (default `24` hours) from `LOCAL_UPLOAD_DIR` (production GCS retention is enforced by the 30-day bucket lifecycle rule).
4. **Expand-and-Contract Migration Discipline**:
   - Because CD applies `alembic upgrade head` before shifting Cloud Run traffic, every new Alembic migration (`0005` onward) MUST be backward compatible with the immediately preceding API revision (no unannotated `DROP TABLE`, `DROP COLUMN`, `RENAME`, or `SET NOT NULL` without `server_default`), verified automatically in CI.
5. **Terminal-State Immutability & Guarded Cleanup ("First Terminal State Wins", amended 2026-12-22)**:
   - Once an `AuditJob` or `TransactionBatchEvaluation` reaches a terminal state (`COMPLETED` or `FAILED`), that terminal state is immutable: no late worker, maintenance sweep, or dispatch-failure handler MAY overwrite `status`, `error_message`, `completed_at`, or summary fields, or persist child anomaly rows.
   - **Worker Transitions**: Worker completion (`_complete`) and failure (`_fail`) MUST execute conditional updates guarded on `status = 'PROCESSING'` (`AuditJob`) or `status = 'RUNNING'` (`TransactionBatchEvaluation`) with `RETURNING id`. On completion, the conditional `UPDATE ... RETURNING id` MUST execute before inserting child `Anomaly` or `FlaggedTransactionAnomaly` rows; if zero rows match (for example, the row was already recovered to `FAILED` by the maintenance sweep or deleted by expired demo-user pruning), zero child rows are persisted and the worker logs and exits cleanly.
   - **Dispatch-Failure Handlers**: `fail_undispatched_job` and `fail_undispatched_batch` (invoked when Cloud Tasks or background dispatch raises after the initial row commit, including lost-response races where Cloud Tasks created and delivered the task anyway) MUST execute conditional updates guarded on `status = 'PENDING'` (`AuditJob`) or `status = 'QUEUED'` (`TransactionBatchEvaluation`) with `RETURNING id`. If zero rows match (the worker has already claimed or completed the work, or maintenance already recovered it), the handler MUST NOT mutate the row or delete its stored upload/payload file and MUST return the persisted row as-is (with `anomalies` eagerly loaded for `TransactionBatchEvaluation`).
   - **Guarded Audit Upload Cleanup**: A worker or dispatch-failure handler MAY delete an `AuditJob`'s source upload file only when it won the transition to `FAILED`, when `_complete` lost the transition (row already `FAILED` or deleted), or when a post-failure state check confirms the row is `FAILED` or deleted. If a worker fails or is cancelled after `_complete` already committed (so `_fail` matches zero rows while the row is `COMPLETED`), or if the persisted status cannot be read, the worker MUST retain the source upload file so the `COMPLETED` job's highlighted Excel export never loses its dataset grid. For `TransactionBatchEvaluation`, the worker deletes `{batch_id}.batch.json` after evaluation (the payload is unused post-completion), while `fail_undispatched_batch` deletes it only when winning the `QUEUED -> FAILED` transition.
6. **Standard-Account Data Retention & Bounded Storage (added 2026-12-22)**:
   - To keep Neon Free Tier storage (`512 MiB`) bounded against both organic growth and multi-account burst abuse (measured at `~0.6 MiB` per full audit and `~0.65 MiB` per full batch), the maintenance sweep MUST prune terminal (`status IN ('COMPLETED', 'FAILED')`), non-sample (`is_sample = false`) `AuditJob` and `TransactionBatchEvaluation` rows owned by standard accounts (`users.is_demo = false`).
   - **Strict Scope Exclusions**: Registered `User` rows (`is_demo = false`), shared sample rows (`is_sample = true`, `user_id IS NULL`), active demo user rows (`users.is_demo = true`, handled separately by item 2), and non-terminal in-flight rows (`PENDING`/`PROCESSING`, `QUEUED`/`RUNNING`) MUST NEVER be deleted by this step.
   - **Execution Order & Precedence**: Standard-account pruning runs **after** expired demo-user pruning (item 2) so cascaded demo records are never counted in `deleted_audit_jobs` or `deleted_batch_evaluations`. For each table (`audit_jobs` and `transaction_batch_evaluations`), the sweep MUST evaluate three bounds in exact sequence so rows removed by an earlier rule do not consume quota in a later rule and every deleted row is counted once:
     1. **Age Cutoff**: Delete matching rows where `created_at < now_utc - STANDARD_DATA_RETENTION_DAYS` (default `30` days, configurable, `>= 1`), aligned with the 30-day GCS bucket lifecycle (Constitution VI).
     2. **Per-Account Cap**: For each standard user (`users.is_demo = false`), retain at most the newest `MAX_AUDIT_JOBS_PER_USER` (default `25`, `>= 1`) surviving terminal `AuditJob` rows and `MAX_BATCH_EVALUATIONS_PER_USER` (default `25`, `>= 1`) surviving terminal `TransactionBatchEvaluation` rows ordered by `created_at DESC, id DESC`, deleting older overflow.
     3. **Global Cap**: Across all standard users (`users.is_demo = false`), retain at most the newest `MAX_STANDARD_AUDIT_JOBS_TOTAL` (default `200`, `>= 1`) surviving terminal `AuditJob` rows and `MAX_STANDARD_BATCH_EVALUATIONS_TOTAL` (default `200`, `>= 1`) surviving terminal `TransactionBatchEvaluation` rows ordered by `created_at DESC, id DESC`, deleting the oldest rows first.
   - **Cascade, Storage & Zero-Migration Indexing**: Deleting parent rows cascades automatically to `anomalies` and `flagged_transaction_anomalies` via `ON DELETE CASCADE`. Underlying storage objects remain governed by the 30-day GCS lifecycle policy in `ENV=production` (the bucket enforces public access prevention, so objects without a DB row are unreachable until GCS expires them, avoiding per-row GCS delete fan-out during the sweep) and the 24-hour local sweep in `ENV=local`. All predicates use existing tables and indexes (`users.is_demo`, `is_sample`, `status`, `ix_audit_jobs_user_created_at`, `ix_batch_evaluations_user_created_at`); no Alembic migration is required.
   - **Sweep Counters & Registration Disclosure**: `POST /api/v1/internal/maintenance/sweep` MUST return the total number of standard-account rows pruned in `deleted_audit_jobs` and `deleted_batch_evaluations` (`MaintenanceSweepResponse`, non-negative integers). The registration UI MUST inform visitors of the retention period and limits in both English and Portuguese (`en.ts`, `ptBR.ts`).

---

### 2.10 `VertexDailyUsage` (`vertex_daily_usage`)

Counts the Vertex AI attempts of the whole project per UTC day, so that cost has a ceiling whatever the number of visitors, addresses or Cloud Run instances (Constitution Principle VI).

| Attribute | Domain Type | Persistence Type | Required | Default | Description |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `usage_date` | `Date` | `DATE` | Yes | — | Primary Key. The UTC day, computed in Python. |
| `attempts` | `Integer` | `INTEGER` | Yes | `0` | `>= 0`. Requests sent to the model that day, retries included. |
| `created_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | First attempt of the day. |
| `updated_at` | `TimestampUTC` | `TIMESTAMPTZ` | Yes | `now() UTC` | Latest attempt of the day. |

#### `VertexDailyUsage` Business Invariants
1. **Global Daily Ceiling**: at most `VERTEX_DAILY_ATTEMPT_LIMIT` (default `30`, minimum `0`) attempts are sent to Vertex AI per UTC day, by executive reports and batch evaluations together. Every retry counts. `0` allows none and MUST NOT query the table.
2. **Atomic Reservation**: each attempt is reserved before it is sent, by one conditional `INSERT ... ON CONFLICT DO UPDATE ... WHERE attempts < limit RETURNING attempts`, committed on its own short session before the request to the model starts.
3. **Fail Closed**: when the reservation is refused, errors or takes longer than 5 seconds, the attempt MUST NOT be sent. The request still completes with its deterministic result and no error reaches the client.
4. **No Spending Without a Call**: a disabled advisor (`VERTEX_AI_ENABLED = false`), a client that cannot be created, a clean batch and a cached report reserve nothing.

---

### 2.11 Rate-Limit Network Normalization, Account Login Throttling & Security Audit Logging (`Feature 007`)

Defense-in-depth controls governing client identity bucketing, brute-force resistance, structured security observability, and PII-safe database error logging across `quantis-api` (without introducing Redis or violating Constitution Principle VI):

1. **IPv6 `/64` Network Grouping Across All IP Rate Limiters**:
   - Every IP-scoped sliding-window rate limiter (`demo`, `register`, `login`, `refresh`, `audit_upload`, `executive_report`, `audit_export`, `batch_evaluation`) MUST normalize the resolved client IP (`normalize_client_ip`) before hashing:
     - **IPv4**: canonical string representation (e.g., `203.0.113.5`).
     - **IPv4-mapped IPv6** (`::ffff:a.b.c.d`): unwrapped to its IPv4 address (`a.b.c.d`) so mapped IPv4 clients never collide into a shared `::ffff:0:0/64` bucket.
     - **IPv6**: masked to its canonical `/64` network prefix (e.g., `2001:db8:abcd:12::/64`), stripping any optional brackets (`[...]`) or zone identifiers (`%...`) prior to masking, so cycling interface IDs within a single `/64` allocation cannot bypass any rate limiter.
     - **Unparseable / Missing**: trimmed non-empty fallback string or `"unknown"`.
   - Raw client IPs MUST NEVER be stored in memory or emitted to logs; only salted SHA-256 digests (`hash_client_ip`, salted with `JWT_SECRET_KEY`) are held in limiter tables.
2. **Per-Account Failed-Login Throttling (`POST /api/v1/auth/login`)**:
   - In addition to the per-network login limit (`LOGIN_RATE_LIMIT_PER_MINUTE`, default `10`/minute/network), `POST /api/v1/auth/login` MUST enforce an in-memory sliding-window failed-login limit per normalized email address:
     - Defaults: `LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW = 10` failed attempts per `LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS = 900` (15 minutes), both configurable (`> 0`) and bounded by `DEFAULT_MAX_KEYS = 10_000`.
     - Key: domain-separated salted SHA-256 digest (`hash_account_key(normalized_email, secret=JWT_SECRET_KEY)` using prefix `account:`) so plaintext emails are never stored in memory and account keys cannot collide with IP keys.
     - **Check-before-work, record-on-failure, reset-on-success**: After the IP rate limit and request-body validation, the endpoint MUST peek (`retry_after`) at the account bucket **before** querying PostgreSQL or acquiring an Argon2id password slot. If already exhausted, it MUST immediately reject with `429 Too Many Requests` (`AUTH_RATE_LIMITED`, generic message, and `Retry-After` header >= 1 s) without extending the lockout window, querying the database, or spending Argon2id CPU.
     - On `AUTH_INVALID_CREDENTIALS` (wrong password, unrecognized email, or demo email), exactly one failure hit MUST be recorded against `account_key` (capped at `limit` so concurrent bursts never inflate the deque). On `200 OK` login success, `account_key` MUST be cleared (`reset`).
     - **Anti-Enumeration**: Unknown emails and demo accounts MUST be throttled identically to registered standard accounts so per-account rate limiting never discloses account existence.
     - **Accepted Targeted-Lockout Trade-Off**: Any per-account failed-login limiter without CAPTCHA, trusted-device cookies, or out-of-band email unlock allows an adversary who already knows a victim's email address to keep the account throttled by sending fresh wrong passwords as slots expire. This is accepted over unbounded distributed brute force and mitigated by the short 15-minute self-healing sliding window, per-network `/64` throttling, and Cloud Monitoring spike alerting.
3. **Structured JSON Security Audit Logging (`app.security`)**:
   - `quantis-api` MUST emit single-line structured JSON log entries on the dedicated `app.security` logger (`propagate = False`, raw `%(message)s` formatter so Google Cloud Logging ingests them as queryable `jsonPayload` with top-level `"severity"` mapped automatically) for authentication lifecycle and rate-limit events:
     - `auth.register.succeeded` (`INFO`), `auth.register.failed` (`WARNING`)
     - `auth.login.succeeded` (`INFO`), `auth.login.failed` (`WARNING`)
     - `auth.demo.succeeded` (`INFO`)
     - `auth.refresh.succeeded` (`INFO`), `auth.refresh.failed` (`WARNING`, distinguishing `token_invalid`, `token_revoked`, `token_expired`, `demo_session_expired`), `auth.refresh.family_revoked` (`WARNING`, emitted when replay revokes active sibling tokens in the same `family_id`)
     - `auth.logout.succeeded` (`INFO`), `auth.logout.failed` (`WARNING`), `auth.logout_all.succeeded` (`INFO`)
     - `auth.password_change.succeeded` (`INFO`), `auth.password_change.failed` (`WARNING`, distinguishing `invalid_credentials` and `demo_account`)
     - `rate_limit.rejected` (`WARNING`, with `scope` in `{"ip", "account"}`, `limiter`, `error_code`, `retry_after`)
   - **Zero-PII Log Invariant**: Security audit logs MUST NEVER contain plaintext email addresses, raw IP addresses, passwords, JWTs, refresh tokens, or financial payloads. Actor correlation fields (`ip_hash`, `account_hash`) MUST be truncated to the first **16 hex characters** of the salted SHA-256 digest; `user_id` (UUID string) is included only when resolved to a real user record.
4. **Database Exception Parameter Redaction**:
   - The async SQLAlchemy engine (`create_async_engine`) MUST enable `hide_parameters=True` so SQLAlchemy never formats bound SQL parameters (emails, token hashes, financial ledger values) into `StatementError` messages or SQL logs. PostgreSQL server-generated `DETAIL:` lines on unhandled constraint violations are separate from SQLAlchemy's parameter formatter (expected business constraints such as duplicate registration emails are caught and converted into domain `AppError`s without logging tracebacks).
