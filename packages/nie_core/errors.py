"""Domain errors. The API layer maps these to sanitized HTTP responses."""

from __future__ import annotations

from typing import Any


class NieError(Exception):
    code = "nie_error"
    http_status = 500

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(NieError):
    code = "not_found"
    http_status = 404


class ConflictError(NieError):
    code = "conflict"
    http_status = 409


class ValidationFailed(NieError):
    code = "validation_failed"
    http_status = 422


class ForbiddenError(NieError):
    code = "forbidden"
    http_status = 403


class UnsupportedMediaType(NieError):
    code = "unsupported_media_type"
    http_status = 415
