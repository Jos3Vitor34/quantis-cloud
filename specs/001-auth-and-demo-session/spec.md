# Feature Specification: Authentication, Users & Recruiter Demo Login

**Feature Branch**: `001-auth-and-demo-session`

**Created**: 2026-10-24

**Status**: Draft

**Input**: User description: "Feature: 01-auth-and-demo-session | Title: Authentication, Users & Recruiter Demo Login | Scope & Requirements: 1. User Management & Registration (Email/password user registration with strict validation, Password hashing via Argon2id, User entity defined in specs/domain.md). 2. Standard Authentication (POST /api/v1/auth/login, POST /api/v1/auth/refresh, POST /api/v1/auth/logout). 3. 1-Click Recruiter Demo Login (POST /api/v1/auth/demo with is_demo=true, rate limiting, TTL, preloaded audit samples). 4. Architecture & Contracts (specs/openapi.yaml, mirrored schemas, strict Red-Green TDD)."

## Clarifications

### Session 2026-10-24

- Q: How should refresh tokens be transmitted between the web client and the authentication endpoints during login, renewal, and logout? → A: JSON Payload (`refresh_token` returned in JSON responses for login/demo/refresh and accepted in JSON request bodies for refresh/logout).
- Q: Which user registration and session inspection endpoints and behaviors should be included in the authentication API contract alongside `/login`, `/refresh`, `/logout`, and `/demo`? → A: `POST /api/v1/auth/register` (returns `201 Created` with created User profile, followed by login) and `GET /api/v1/auth/me` (returns current authenticated user's profile).
- Q: What should the session time-to-live (TTL), refresh behavior, and rate-limit policy be for 1-Click Recruiter Demo sessions? → A: 1-Hour Hard TTL + 10 requests/hour/IP rate limit; returns standard `access_token` (15–30 min) + `refresh_token` capped at 1 hour maximum session lifetime from demo user creation.
- Q: How should preloaded audit samples be handled within the scope of Feature 01 when a 1-Click Recruiter Demo session is created? → A: Flag-Based Access (`is_demo = true`); `POST /api/v1/auth/demo` provisions the temporary `User` (`is_demo = true`) and session tokens, and preloaded audit samples are unlocked via the `is_demo = true` flag/claim rather than cloning sample rows per demo login.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 1-Click Recruiter Demo Login (Priority: P1)

A technical recruiter or evaluator visits the platform to assess its statistical auditing and financial reporting capabilities without wanting to fill out a registration form or provide personal credentials. With a single click, they launch an isolated, temporary demo session pre-populated with realistic audit sample data so they can immediately explore anomaly reports and platform features.

**Why this priority**: The 1-Click Recruiter Demo is the primary entry point for portfolio evaluation and instant product onboarding. Delivering friction-free access to preloaded audit samples provides immediate standalone value.

**Independent Test**: Can be fully tested by triggering the 1-click demo session action from an unauthenticated state and verifying that an active, time-limited session flagged as a demo user (`is_demo = true`) is established with access to preloaded audit sample records.

**Acceptance Scenarios**:

1. **Given** an unauthenticated visitor on the login screen, **When** they trigger the 1-Click Recruiter Demo Login, **Then** the system provisions a temporary demo user account (`is_demo = true`), issues valid session credentials, and grants immediate access to preloaded audit samples.
2. **Given** an active demo user session, **When** the demo session reaches its configured time-to-live (TTL) expiration, **Then** the system rejects subsequent authenticated requests and prompts the user to start a new session or register.
3. **Given** repeated demo session creation requests from the same source exceeding the allowed rate threshold, **When** another demo login request is submitted within the rate-limit window, **Then** the system blocks the request with a clear rate-limit error to prevent abuse and resource exhaustion.

---

### User Story 2 - Standard User Registration & Login (Priority: P2)

A financial analyst or auditor wants a dedicated, persistent account to upload and audit their own spreadsheets securely. They register with an email address and strong password, and subsequently sign in using those credentials to access their private workspace.

**Why this priority**: Persistent accounts are essential for real users to manage ongoing financial audits securely across multiple work sessions.

**Independent Test**: Can be tested independently by submitting valid registration details to create a new non-demo user account (`is_demo = false`), logging in with those credentials, and verifying that short-lived access credentials and a revocable refresh credential are issued.

**Acceptance Scenarios**:

1. **Given** an unauthenticated visitor, **When** they submit a valid, unused email address and a password meeting complexity rules, **Then** the system creates a persistent user record (`is_demo = false`) with a non-reversible cryptographic password hash and returns confirmation without exposing sensitive credential data.
2. **Given** an unauthenticated visitor, **When** they attempt to register with a malformed email address, a weak password, or an email address that is already registered, **Then** the system rejects the registration with a descriptive validation or conflict message.
3. **Given** a registered user with valid credentials, **When** they submit their email and password to sign in, **Then** the system verifies the credentials and issues a short-lived access token (valid for 15–30 minutes) along with a secure refresh token (valid for 7 days).
4. **Given** a login attempt with an unrecognized email or incorrect password, **When** the request is processed, **Then** the system denies access with a generic authentication failure message that does not reveal whether the email address exists.

---

### User Story 3 - Seamless Session Renewal & Secure Logout (Priority: P3)

An authenticated user working on a multi-step financial audit needs their session to remain active without frequent re-authentication while their refresh credential is valid, and needs the ability to explicitly sign out to immediately invalidate their session on shared or personal devices.

**Why this priority**: Balances strong security (short-lived access credentials) with smooth user experience (seamless token rotation) and explicit session termination.

**Independent Test**: Can be tested by taking a valid refresh credential from an active session, requesting a credential rotation, verifying that a new access and refresh credential pair is issued while the prior refresh credential is invalidated, and then executing logout to confirm the newest refresh credential can no longer be used.

**Acceptance Scenarios**:

1. **Given** an authenticated user with an expired short-lived access credential and a valid, unrevoked refresh credential, **When** the client requests session renewal, **Then** the system validates the refresh credential against its stored hash, revokes the used refresh credential, and issues a fresh access credential and a new rotated refresh credential.
2. **Given** a refresh credential that has already been rotated, revoked, or expired, **When** a client attempts to use it to renew a session, **Then** the system rejects the request and denies session renewal.
3. **Given** an authenticated user with an active session, **When** the user initiates logout, **Then** the system revokes the active refresh credential so it cannot be used for any future session renewals.

---

### Edge Cases

- **Concurrent Refresh Requests / Token Reuse**: When an already-rotated refresh credential is presented again (potential credential replay or race condition), the system rejects the request immediately and prevents new credentials from being issued.
- **Email Case & Whitespace Normalization**: Registering or signing in with `User@Example.com ` vs `user@example.com` normalizes the email (trimmed and lowercased) so duplicate accounts cannot be created through casing differences.
- **Demo Account Credential Isolation**: Demo accounts created via 1-Click Recruiter Demo cannot be used to log in via standard email/password authentication unless explicitly converted or registered, and cannot access private data belonging to other demo or standard users.
- **Expired Demo Session Cleanup**: When a demo user's TTL elapses, any attempt to refresh the session is denied even if the refresh token lifetime would normally allow renewal for standard users.
- **Malformed or Tampered Credentials**: Requests presenting malformed, expired, or signature-invalid credentials receive standardized unauthorized responses without leaking internal error traces.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST allow new users to register an account via `POST /api/v1/auth/register` using an email address and password, enforcing strict email format validation, email normalization (lowercase and trimmed whitespace), uniqueness checks, and password strength rules (minimum 8 characters, maximum 128 characters, containing at least one letter and one digit), returning the created user profile (`201 Created`) without issuing session tokens until login. *(Amended 2026-12-22: the registration screen MUST disclose the standard-account data retention window and caps in English and Portuguese; see `specs/domain.md` §2.1 & §2.9.)*
- **FR-002**: System MUST store user passwords exclusively as non-reversible cryptographic hashes (using Argon2id parameters) and MUST NEVER return password hashes or plaintext passwords in any response or log.
- **FR-003**: System MUST define and persist the core `User` entity with the following attributes: unique identifier (`id`), normalized email address (`email`), password hash (`hashed_password`), demo status indicator (`is_demo`), creation timestamp (`created_at`), and last-updated timestamp (`updated_at`), and expose `GET /api/v1/auth/me` to return the authenticated user's profile (`id`, `email`, `is_demo`, `created_at`, `updated_at`).
- **FR-004**: System MUST authenticate standard users via email and password and return both a short-lived access credential (15–30 minutes validity) and a revocable refresh credential (7 days validity) explicitly in the JSON response payload.
- **FR-005**: System MUST store only a cryptographic hash of issued refresh credentials along with expiration and revocation state, rather than storing raw refresh tokens in persistent storage.
- **FR-006**: System MUST support session renewal by accepting the `refresh_token` in the JSON request body, validating it against its stored hash, rotating both the access credential and refresh credential in the JSON response payload, and immediately invalidating the previously used refresh credential.
- **FR-007**: System MUST allow users to log out by submitting their active `refresh_token` in the JSON request body to explicitly revoke it, preventing any subsequent session renewal with that credential.
- **FR-008**: System MUST provide a 1-Click Recruiter Demo authentication capability (`POST /api/v1/auth/demo`) that provisions a scoped temporary user session (`is_demo = true`) without requiring registration or user-supplied credentials, returning the standard token response payload (`access_token` and `refresh_token`).
- **FR-009**: System MUST enforce a rate limit of 10 demo session creations per client IP per hour on `POST /api/v1/auth/demo` and enforce a hard 1-hour session time-to-live (TTL) from demo user creation (capping demo refresh token expiration and denying any renewal or authenticated access once the 1-hour TTL has elapsed).
- **FR-010**: System MUST encode or expose the `is_demo = true` status on demo user records and session claims so downstream audit views and endpoints can automatically unlock preloaded read-only sample audit records without duplicating database rows per demo login.
- **FR-011**: System MUST maintain synchronized domain and API contract specifications (`specs/domain.md` and `specs/openapi.yaml`) defining all authentication endpoints, request/response schemas, and standardized error responses prior to implementation, with all specification and code artifacts written 100% in English.

### Key Entities *(include if feature involves data)*

- **User**: Represents an individual actor in the system (either a persistent registered analyst or a temporary recruiter demo evaluator). Key attributes: `id`, `email`, `hashed_password`, `is_demo`, `created_at`, `updated_at`.
- **RefreshToken (`refresh_tokens`)**: Represents a revocable long-lived session credential linked to a `User`. Key attributes: `id`, `user_id`, `token_hash`, `expires_at`, `revoked_at`, and `created_at`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Evaluators using the 1-Click Recruiter Demo can transition from the landing/login screen to viewing preloaded audit samples in under 3 seconds with zero form fields required.
- **SC-002**: Standard users can complete account registration and initial sign-in in under 60 seconds, with 100% of invalid email or weak password submissions rejected with clear, actionable feedback.
- **SC-003**: 100% of revoked, expired, or previously rotated refresh credentials are rejected upon reuse across all automated security and contract verification scenarios.
- **SC-004**: Rate limiting on the demo session endpoint blocks 100% of requests exceeding the configured threshold per client window without degrading authentication availability for legitimate users.
- **SC-005**: 100% of authentication endpoints, payload schemas, and error responses match the canonical domain and API contracts (`specs/domain.md` and `specs/openapi.yaml`), verified by automated contract tests before implementation code is merged.

## Assumptions

- **Access Token Lifetime Default**: Short-lived access credentials default to a 15-minute expiration window (within the required 15–30 minute range), while standard refresh credentials expire after 7 days.
- **Demo Session TTL & Rate Limit Defaults**: Temporary recruiter demo sessions default to a 1-hour session TTL and a rate limit of 10 demo session creations per IP address per hour, sufficient for recruiter evaluation while protecting serverless cost guardrails.
- **Demo User Email Convention**: Temporary demo users generated via the 1-Click Demo flow receive a system-generated unique placeholder email (e.g., `demo-<uuid>@demo.quantis.local`) and a locked/non-interactive password hash so they conform to the `User` entity invariants (`id`, `email`, `hashed_password`, `is_demo=true`, `created_at`, `updated_at`).
- **Preloaded Sample Data Scope**: Feature 01 provisions the temporary `User` (`is_demo = true`) and authenticated session credentials; preloaded audit sample datasets are unlocked via the `is_demo = true` attribute/claim rather than cloning `AuditJob` rows during demo session creation.
