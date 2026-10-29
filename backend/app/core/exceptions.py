from app.schemas.auth import ErrorCode


class AuthError(Exception):
    """Domain error rendered as `ErrorResponse` (`{detail, error_code}`) by the app handlers."""

    def __init__(
        self,
        error_code: ErrorCode,
        detail: str,
        *,
        status_code: int = 401,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail
        self.status_code = status_code
        self.headers = headers
