"""Domain exceptions raised by the service layer.

The API layer maps every `DomainError` to a JSON response via
`config.exceptions.exception_handler`, so services never import DRF.
"""


class DomainError(Exception):
    status_code = 400
    code = "domain_error"

    def __init__(self, message, code=None):
        super().__init__(message)
        if code is not None:
            self.code = code


class InvalidStateTransition(DomainError):
    code = "invalid_state_transition"


class InsufficientBalance(DomainError):
    code = "insufficient_balance"


class ActiveSessionExists(DomainError):
    code = "active_session_exists"


class PermissionDeniedError(DomainError):
    status_code = 403
    code = "forbidden"


class NotFoundError(DomainError):
    status_code = 404
    code = "not_found"
