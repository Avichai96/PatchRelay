"""The JSON responses for the errors every app of this project can raise."""

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.exceptions import AppError

logger = logging.getLogger(__name__)


class ErrorHandlers:
    """Registers the handlers that turn errors into JSON responses."""

    @staticmethod
    def add(app: FastAPI) -> None:
        """Answer an AppError with its status and any other error with a 500."""

        @app.exception_handler(AppError)
        async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
            # A 5xx is the server's fault, so the error it was raised from is logged.
            if error.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                logger.error(
                    "%s %s failed: %s",
                    request.method,
                    request.url.path,
                    error.message,
                    exc_info=error,
                )
            return JSONResponse(
                status_code=error.status_code,
                content={"detail": error.message},
                headers=error.headers,
            )

        @app.exception_handler(Exception)
        async def handle_unexpected_error(_: Request, error: Exception) -> JSONResponse:
            # Starlette re-raises the error after this response, so the server logs it.
            return JSONResponse(
                status_code=500, content={"detail": "Internal server error"}
            )
