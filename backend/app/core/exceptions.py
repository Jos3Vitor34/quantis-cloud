import uuid
from enum import StrEnum


class ErrorCode(StrEnum):
    AUTH_EMAIL_ALREADY_EXISTS = "AUTH_EMAIL_ALREADY_EXISTS"
    AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
    AUTH_TOKEN_INVALID = "AUTH_TOKEN_INVALID"  # noqa: S105 - error code, not a credential
    AUTH_TOKEN_EXPIRED = "AUTH_TOKEN_EXPIRED"  # noqa: S105
    AUTH_TOKEN_REVOKED = "AUTH_TOKEN_REVOKED"  # noqa: S105
    AUTH_DEMO_SESSION_EXPIRED = "AUTH_DEMO_SESSION_EXPIRED"
    AUTH_DEMO_RATE_LIMITED = "AUTH_DEMO_RATE_LIMITED"
    AUTH_RATE_LIMITED = "AUTH_RATE_LIMITED"
    # Feature 008 (password changes).
    AUTH_DEMO_FORBIDDEN = "AUTH_DEMO_FORBIDDEN"
    # Features 002 (spreadsheet audits) and 003 (executive reports, exports); the order mirrors
    # ErrorResponse.error_code in openapi.yaml.
    AUDIT_FILE_TOO_LARGE = "AUDIT_FILE_TOO_LARGE"
    AUDIT_FILE_INVALID = "AUDIT_FILE_INVALID"
    AUDIT_JOB_NOT_FOUND = "AUDIT_JOB_NOT_FOUND"
    AUDIT_JOB_NOT_COMPLETED = "AUDIT_JOB_NOT_COMPLETED"
    AUDIT_RATE_LIMITED = "AUDIT_RATE_LIMITED"
    AUDIT_REPORT_RATE_LIMITED = "AUDIT_REPORT_RATE_LIMITED"
    AUDIT_EXPORT_RATE_LIMITED = "AUDIT_EXPORT_RATE_LIMITED"
    # Feature 004 (transaction batch anomaly evaluation).
    BATCH_EVALUATION_NOT_FOUND = "BATCH_EVALUATION_NOT_FOUND"
    BATCH_EVALUATION_RATE_LIMITED = "BATCH_EVALUATION_RATE_LIMITED"
    # Any route that cannot go on without the file storage.
    STORAGE_UNAVAILABLE = "STORAGE_UNAVAILABLE"
    VALIDATION_ERROR = "VALIDATION_ERROR"


class AppError(Exception):
    """Domain error rendered as `ErrorResponse` (`{detail, error_code}`) by the app handlers.

    `log_user_id` names the account a refused credential belongs to. It is for the security log
    only and never part of the response.
    """

    def __init__(
        self,
        error_code: ErrorCode,
        detail: str,
        *,
        status_code: int = 401,
        headers: dict[str, str] | None = None,
        log_user_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail
        self.status_code = status_code
        self.headers = headers
        self.log_user_id = log_user_id
