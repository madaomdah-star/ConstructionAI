"""Domain exception hierarchy and FastAPI exception handlers.

All application errors derive from :class:`ConstructionAIError`, each carrying an
HTTP status code and a machine-readable ``code``.  :func:`register_exception_handlers`
wires them into a FastAPI app so responses are uniform JSON envelopes.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.logging import get_logger

logger = get_logger(__name__)


class ConstructionAIError(Exception):
    """Base class for all handled application errors."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            payload["details"] = self.details
        return payload


class ValidationError(ConstructionAIError):
    """Invalid client input (bad file, unsupported format, malformed request)."""

    status_code = 422
    code = "validation_error"


class NotFoundError(ConstructionAIError):
    """A requested resource (job, result, file) does not exist."""

    status_code = 404
    code = "not_found"


class ConflictError(ConstructionAIError):
    """The request conflicts with the current state (e.g. job already running)."""

    status_code = 409
    code = "conflict"


class DrawingParsingError(ConstructionAIError):
    """The drawing (PDF, DXF, or DWG) could not be parsed."""

    status_code = 422
    code = "drawing_parsing_error"


class PDFParsingError(DrawingParsingError):
    """The PDF drawing could not be parsed."""

    code = "pdf_parsing_error"


class ProcessingError(ConstructionAIError):
    """A failure occurred inside the analysis pipeline."""

    status_code = 500
    code = "processing_error"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach uniform JSON error handlers to *app*."""

    @app.exception_handler(ConstructionAIError)
    async def _handle_app_error(_: Request, exc: ConstructionAIError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.exception("Application error: %s", exc.message)
        else:
            logger.warning("Application error [%s]: %s", exc.code, exc.message)
        return JSONResponse(status_code=exc.status_code, content={"error": exc.to_payload()})

    @app.exception_handler(Exception)
    async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Internal server error"}},
        )
