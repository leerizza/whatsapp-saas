"""One error shape for every failure, as defined by the contract's Error schema."""

import logging
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.logging import correlation_id

logger = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def unauthenticated() -> ApiError:
    return ApiError(401, "UNAUTHENTICATED", "Sign in is required.")


def not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "The resource was not found.")


def forbidden() -> ApiError:
    return ApiError(403, "FORBIDDEN", "Your role does not allow this action.")


def error_response(
    status: int,
    code: str,
    message: str,
    details: list[dict[str, object]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, object] = {
        "code": code,
        "message": message,
        "correlation_id": correlation_id.get(),
    }
    if details is not None:
        body["details"] = details
    return JSONResponse(body, status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return error_response(exc.status, exc.code, exc.message, headers=headers)

    @app.exception_handler(RequestValidationError)
    def handle_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Submitted values are left out: they may contain personal data.
        details: list[dict[str, object]] = [
            {"field": ".".join(str(part) for part in item["loc"]), "reason": item["msg"]}
            for item in exc.errors()
        ]
        return error_response(422, "VALIDATION_ERROR", "The request is invalid.", details)

    @app.exception_handler(HTTPException)
    def handle_http(_: Request, exc: HTTPException) -> JSONResponse:
        return error_response(exc.status_code, f"HTTP_{exc.status_code}", str(exc.detail))
