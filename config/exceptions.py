from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from apps.common.exceptions import DomainError


def exception_handler(exc, context):
    """Render domain errors (state/balance/idempotency rules) as clean JSON responses.

    Invalid state transitions and other business-rule violations return HTTP 400
    with a machine-readable `code` and a human-readable `detail`.
    """
    if isinstance(exc, DomainError):
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status_code)
    return drf_exception_handler(exc, context)
