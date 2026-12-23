from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler


class DomainError(Exception):
    """A rule of the business was broken. Becomes a JSON error the UI can show."""

    status = 400
    code = "invalid"

    def __init__(self, message, *, code=None, status=None, **extra):
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.status = status or self.status
        self.extra = extra


def _first_message(data):
    if isinstance(data, dict):
        for key, value in data.items():
            message = _first_message(value)
            return message if key in ("detail", "non_field_errors") else f"{key}: {message}"
    if isinstance(data, list) and data:
        return _first_message(data[0])
    return str(data)


def exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return Response(
            {"code": exc.code, "message": exc.message, **exc.extra}, status=exc.status
        )
    response = drf_handler(exc, context)
    if response is not None:
        response.data = {
            "code": getattr(exc, "default_code", "error"),
            "message": _first_message(response.data),
            "fields": response.data if response.status_code == 400 else None,
        }
    return response
