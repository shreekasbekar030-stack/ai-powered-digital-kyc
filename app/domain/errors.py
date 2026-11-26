"""Domain errors mapped to the HTTP error envelope."""


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, details: dict | None = None) -> None:
        self.message = message
        self.details = details or {}
        super().__init__(message)


class BadRequest(AppError):
    status_code = 400
    code = "bad_request"


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class InvalidState(AppError):
    status_code = 409
    code = "invalid_state"


class Unprocessable(AppError):
    status_code = 422
    code = "validation_error"


class Unavailable(AppError):
    status_code = 503
    code = "unavailable"
